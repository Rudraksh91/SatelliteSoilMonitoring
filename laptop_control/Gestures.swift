// Hand shapes -> laptop actions. No camera or screen code here, so it can be tested on its own.
import Foundation
import CoreGraphics

/// Joints of one hand, mirrored like a selfie, origin top-left, both axes measured in image heights.
struct Joints {
    var wrist, thumbTip, indexMCP, indexPIP, indexTip, middleMCP, middlePIP, middleTip, ringPIP, ringTip, littlePIP, littleTip: CGPoint
}
enum Pose: String { case point, pinch, rightPinch, two, open, fist, other }
struct Hand { var pose: Pose; var at: CGPoint }          // at: 0...1 across the camera picture
enum Direction { case left, right, up, down }
enum Action: Equatable {
    case toggled(Bool), move(CGPoint), down, up, rightClick, scroll(CGFloat), swipe(Direction), zoom(Bool)
}

func dist(_ a: CGPoint, _ b: CGPoint) -> CGFloat { hypot(a.x - b.x, a.y - b.y) }

func readHand(_ j: Joints, aspect: CGFloat, wasPinching: Bool) -> Hand {
    let size = max(dist(j.wrist, j.middleMCP), 0.0001)
    func out(_ tip: CGPoint, _ joint: CGPoint) -> Bool { dist(j.wrist, tip) > dist(j.wrist, joint) * 1.15 }
    let index = out(j.indexTip, j.indexPIP), middle = out(j.middleTip, j.middlePIP)
    let ring = out(j.ringTip, j.ringPIP), little = out(j.littleTip, j.littlePIP)
    let indexGap = dist(j.thumbTip, j.indexTip) / size, middleGap = dist(j.thumbTip, j.middleTip) / size
    let limit: CGFloat = wasPinching ? 0.5 : 0.3
    var pose = Pose.other
    if indexGap < limit && out(j.indexTip, j.indexMCP) && indexGap <= middleGap { pose = .pinch }
    else if middleGap < 0.3 && out(j.middleTip, j.middleMCP) && indexGap > 0.5 { pose = .rightPinch }
    else if index && middle && ring && little { pose = .open }
    else if index && middle && !ring && !little { pose = .two }
    else if index && !middle && !ring && !little { pose = .point }
    else if !index && !middle && !ring && !little { pose = .fist }
    // The knuckle, not the fingertip, steers: it barely moves when you pinch, so clicks land where you aimed.
    return Hand(pose: pose, at: CGPoint(x: j.indexMCP.x / aspect, y: j.indexMCP.y))
}

/// The middle part of the camera picture covers the whole screen, so you never have to reach the edges.
func toScreen(_ p: CGPoint) -> CGPoint {
    func stretch(_ v: CGFloat, _ lo: CGFloat, _ hi: CGFloat) -> CGFloat { min(max((v - lo) / (hi - lo), 0), 1) }
    return CGPoint(x: stretch(p.x, 0.22, 0.78), y: stretch(p.y, 0.3, 0.75))
}

final class Controller {
    private(set) var on = false                            // always starts OFF
    private var cursor: CGPoint?, holding = false, pinchStart: CGPoint?, dragging = false
    private var palmSince: Double?, palmStart = CGPoint.zero, palmUsed = false
    private var trail: [(CGPoint, Double)] = [], quietUntil = 0.0
    private var lastPose = Pose.other, frames = 0, scrollY: CGFloat?, span: CGFloat?

    func release() -> [Action] {
        pinchStart = nil; dragging = false
        guard holding else { return [] }
        holding = false; return [.up]
    }
    func turnOff() -> [Action] { let a = release(); on = false; return a + [.toggled(false)] }

    func update(_ hands: [Hand], time t: Double) -> [Action] {
        var actions: [Action] = []
        let one = hands.count == 1 ? hands[0] : nil
        let pose = one?.pose ?? .other
        frames = pose == lastPose ? frames + 1 : 1
        lastPose = pose

        // open palm held still = ON / OFF
        if let h = one, pose == .open {
            if palmSince == nil || dist(h.at, palmStart) > 0.05 { palmSince = t; palmStart = h.at }
            if !palmUsed && t - palmSince! > 1.2 {
                palmUsed = true; trail = []
                if on { return turnOff() }
                on = true; return [.toggled(true)]
            }
        } else { palmSince = nil; palmUsed = false }
        if !on { return [] }

        // two pinching hands = zoom
        if hands.count == 2 && hands.allSatisfy({ $0.pose == .pinch }) {
            actions += release()
            let s = dist(hands[0].at, hands[1].at)
            if let old = span, old > 0.02 {
                if s / old > 1.25 { actions.append(.zoom(true)); span = s }
                else if s / old < 0.8 { actions.append(.zoom(false)); span = s }
            } else { span = s }
            return actions
        }
        span = nil

        // point = move, pinch = click / drag
        if let h = one, pose == .point || pose == .pinch {
            let target = toScreen(h.at)
            var next = cursor ?? target
            let k = min(max(dist(next, target) * 6, 0.15), 0.85)   // smooth when still, quick when moving
            next = CGPoint(x: next.x + (target.x - next.x) * k, y: next.y + (target.y - next.y) * k)
            if pose == .pinch {
                if pinchStart == nil { pinchStart = target }
                if !holding && frames >= 2 { holding = true; actions.append(.down) }
                if dist(target, pinchStart!) > 0.04 { dragging = true }
                if dragging { cursor = next; actions.append(.move(next)) }    // stays put for a clean click
            } else {
                actions += release()
                cursor = next; actions.append(.move(next))
            }
        } else { actions += release() }

        if pose == .rightPinch && frames == 3 && t >= quietUntil { actions.append(.rightClick); quietUntil = t + 0.8 }

        // two fingers up/down = scroll
        if let h = one, pose == .two {
            if let y = scrollY, frames >= 3 { let d = h.at.y - y; if abs(d) > 0.004 { actions.append(.scroll(d * 2500)) } }
            scrollY = h.at.y
        } else { scrollY = nil }

        // open hand swipe = change desktop / see all windows
        if let h = one, pose == .open, t >= quietUntil {
            trail.append((h.at, t)); trail.removeAll { t - $0.1 > 0.35 }
            let dx = h.at.x - trail[0].0.x, dy = h.at.y - trail[0].0.y
            var dir: Direction?
            if abs(dx) > 0.2 && abs(dx) > 1.8 * abs(dy) { dir = dx < 0 ? .left : .right }
            else if abs(dy) > 0.22 && abs(dy) > 1.8 * abs(dx) { dir = dy < 0 ? .up : .down }
            if let d = dir { actions.append(.swipe(d)); trail = []; quietUntil = t + 1.0; palmUsed = true }
        } else { trail = [] }
        return actions
    }
}
