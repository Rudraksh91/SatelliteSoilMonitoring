// ./test.sh — checks the gesture rules with made-up hand positions.
import Foundation
import CoreGraphics

func check(_ ok: Bool, _ what: String) { if !ok { print("FAILED: \(what)"); exit(1) } }

// An upright right hand: wrist low, fingers up. up = which fingers are straight (index, middle, ring, little).
func joints(_ up: [Bool], thumb: CGPoint = CGPoint(x: 0.3, y: 0.62)) -> Joints {
    let xs: [CGFloat] = [0.45, 0.5, 0.55, 0.6]
    func pip(_ i: Int) -> CGPoint { CGPoint(x: xs[i], y: 0.54) }
    func tip(_ i: Int) -> CGPoint { CGPoint(x: xs[i], y: up[i] ? 0.42 : 0.68) }
    return Joints(wrist: CGPoint(x: 0.5, y: 0.8), thumbTip: thumb, indexMCP: CGPoint(x: xs[0], y: 0.62), indexPIP: pip(0), indexTip: tip(0),
                  middleMCP: CGPoint(x: xs[1], y: 0.62), middlePIP: pip(1), middleTip: tip(1), ringPIP: pip(2), ringTip: tip(2), littlePIP: pip(3), littleTip: tip(3))
}
func pose(_ j: Joints) -> Pose { readHand(j, aspect: 1, wasPinching: false).pose }
func hand(_ p: Pose, _ x: CGFloat = 0.5, _ y: CGFloat = 0.5) -> Hand { Hand(pose: p, at: CGPoint(x: x, y: y)) }
func turnedOn() -> Controller {
    let c = Controller()
    for i in 0...14 { _ = c.update([hand(.open)], time: Double(i) * 0.1) }
    check(c.on, "open palm turns it on")
    return c
}
func run(_ c: Controller, _ hands: [[Hand]], from: Double) -> [Action] {
    hands.enumerated().flatMap { c.update($0.element, time: from + Double($0.offset) * 0.04) }
}

@main
struct Tests {
    static func main() {
        check(pose(joints([true, true, true, true])) == .open, "open")
        check(pose(joints([false, false, false, false])) == .fist, "fist")
        check(pose(joints([true, false, false, false])) == .point, "point")
        check(pose(joints([true, true, false, false])) == .two, "two fingers")
        check(pose(joints([true, false, false, false], thumb: CGPoint(x: 0.45, y: 0.43))) == .pinch, "pinch")
        check(pose(joints([false, true, false, false], thumb: CGPoint(x: 0.5, y: 0.43))) == .rightPinch, "right pinch")

        let off = Controller()
        check(run(off, [[hand(.point)], [hand(.pinch)], [hand(.pinch)], [hand(.two)]], from: 0).isEmpty, "nothing happens while OFF")

        var c = turnedOn()
        var a = run(c, [[hand(.point)], [hand(.pinch)], [hand(.pinch)], [hand(.pinch)], [hand(.point)]], from: 5)
        check(a.filter { $0 == .down }.count == 1 && a.filter { $0 == .up }.count == 1, "one pinch = one click")

        c = turnedOn()
        a = run(c, [[hand(.pinch)], [hand(.pinch)], []], from: 5)
        check(a.last == .up, "losing the hand releases the button")

        c = turnedOn()
        a = run(c, (0...6).map { [hand(.open, 0.8 - CGFloat($0) * 0.05)] }, from: 5)
        check(a == [.swipe(.left)], "one swipe, one action")

        c = turnedOn()
        a = run(c, (0...5).map { [hand(.two, 0.5, 0.4 + CGFloat($0) * 0.02)] }, from: 5)
        check(!a.isEmpty && a.allSatisfy { if case .scroll(let d) = $0 { return d > 0 }; return false }, "two fingers scroll")

        c = turnedOn()
        a = run(c, [[hand(.pinch, 0.4), hand(.pinch, 0.6)], [hand(.pinch, 0.3), hand(.pinch, 0.7)]], from: 5)
        check(a == [.zoom(true)], "two pinches zoom")

        c = turnedOn()
        check(run(c, (0...40).map { _ in [hand(.open)] }, from: 2).isEmpty, "keeping the palm up does not flip it back")
        _ = c.update([hand(.fist)], time: 4)
        a = run(c, (0...40).map { _ in [hand(.open)] }, from: 5)
        check(a == [.toggled(false)] && !c.on, "open palm turns it off again")
        print("gesture tests OK")
    }
}
