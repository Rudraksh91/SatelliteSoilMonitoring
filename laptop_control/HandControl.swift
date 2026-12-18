// Control the Mac with your hands. Camera frames are read by Apple's Vision framework on this laptop; nothing is saved or sent.
import AppKit
import AVFoundation
import Vision
import ApplicationServices

/// Turns actions into real mouse and keyboard events.
final class Mac {
    private var position = CGPoint.zero, pressed = false, lastClick = Date.distantPast, lastAt = CGPoint.zero, clicks = 1
    private func mouse(_ type: CGEventType, _ button: CGMouseButton = .left, clickState: Int = 1) {
        let e = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: position, mouseButton: button)
        e?.setIntegerValueField(.mouseEventClickState, value: Int64(clickState))
        e?.post(tap: .cghidEventTap)
    }
    private func key(_ code: CGKeyCode, _ flags: CGEventFlags) {
        for isDown in [true, false] {
            let e = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: isDown)
            e?.flags = flags; e?.post(tap: .cghidEventTap)
        }
    }
    func perform(_ action: Action) {
        switch action {
        case .move(let p):
            let screen = CGDisplayBounds(CGMainDisplayID())
            position = CGPoint(x: screen.minX + p.x * (screen.width - 1), y: screen.minY + p.y * (screen.height - 1))
            mouse(pressed ? .leftMouseDragged : .mouseMoved)
        case .down:
            position = CGEvent(source: nil)?.location ?? position
            clicks = Date().timeIntervalSince(lastClick) < 0.6 && dist(position, lastAt) < 25 ? clicks + 1 : 1   // two quick pinches = double click
            lastClick = Date(); lastAt = position; pressed = true
            mouse(.leftMouseDown, clickState: clicks)
        case .up:
            position = CGEvent(source: nil)?.location ?? position
            pressed = false; mouse(.leftMouseUp, clickState: clicks)
        case .rightClick:
            position = CGEvent(source: nil)?.location ?? position
            mouse(.rightMouseDown, .right); mouse(.rightMouseUp, .right)
        case .scroll(let dy):
            CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1, wheel1: Int32(dy), wheel2: 0, wheel3: 0)?.post(tap: .cghidEventTap)
        case .swipe(let d):
            let arrows: CGEventFlags = [.maskControl, .maskSecondaryFn, .maskNumericPad]
            // like a trackpad: swiping left brings the desktop on the right
            switch d { case .left: key(124, arrows); case .right: key(123, arrows); case .up: key(126, arrows); case .down: key(125, arrows) }
        case .zoom(let bigger): key(bigger ? 24 : 27, .maskCommand)
        case .toggled: break
        }
    }
}

final class App: NSObject, NSApplicationDelegate, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let session = AVCaptureSession(), controller = Controller(), mac = Mac()
    private let queue = DispatchQueue(label: "camera")
    private let status = NSTextField(labelWithString: "Starting…"), dots = CAShapeLayer()
    private var window: NSPanel!, wasPinching = false

    func applicationDidFinishLaunching(_ note: Notification) {
        buildWindow()
        _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
        // Esc on the real keyboard switches hand control off, whichever app is in front.
        NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { [weak self] e in
            guard let self = self, e.keyCode == 53, self.controller.on else { return }
            self.controller.turnOff().forEach { self.mac.perform($0) }
            self.show()
        }
        AVCaptureDevice.requestAccess(for: .video) { ok in
            DispatchQueue.main.async { if ok { self.startCamera() } else { self.status.stringValue = "Camera not allowed. System Settings → Privacy → Camera." } }
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ note: Notification) { controller.release().forEach { mac.perform($0) } }

    private func buildWindow() {
        let w: CGFloat = 320, screen = NSScreen.main!.visibleFrame
        window = NSPanel(contentRect: NSRect(x: screen.maxX - w - 16, y: screen.minY + 16, width: w, height: 410),
                         styleMask: [.titled, .closable, .nonactivatingPanel], backing: .buffered, defer: false)
        window.title = "Hand Control"; window.level = .floating; window.hidesOnDeactivate = false
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        let view = NSView(frame: NSRect(x: 0, y: 0, width: w, height: 410))
        let preview = NSView(frame: NSRect(x: 0, y: 170, width: w, height: 240))
        preview.wantsLayer = true
        let video = AVCaptureVideoPreviewLayer(session: session)
        video.frame = preview.bounds; video.videoGravity = .resizeAspect
        dots.frame = preview.bounds; dots.fillColor = NSColor.systemGreen.cgColor
        preview.layer!.addSublayer(video); preview.layer!.addSublayer(dots)
        status.frame = NSRect(x: 10, y: 140, width: w - 20, height: 22); status.font = .boldSystemFont(ofSize: 14)
        let help = NSTextField(wrappingLabelWithString: """
        ✋ Hold open palm still: ON / OFF
        ☝️ One finger: move the pointer
        🤏 Thumb + index: click (twice = double), hold to drag
        Thumb + middle: right click
        ✌️ Two fingers up / down: scroll
        ✋ Swipe left / right: other desktop. Up: all windows
        🤏🤏 Two pinches apart / together: zoom
        Esc key: OFF
        """)
        help.frame = NSRect(x: 10, y: 6, width: w - 20, height: 130); help.font = .systemFont(ofSize: 11)
        [preview, status, help].forEach { view.addSubview($0) }
        window.contentView = view; window.orderFrontRegardless()
    }

    private func startCamera() {
        guard let camera = AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: camera), session.canAddInput(input) else {
            status.stringValue = "No camera found."; return
        }
        session.sessionPreset = .vga640x480
        session.addInput(input)
        let output = AVCaptureVideoDataOutput()
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: queue)
        session.addOutput(output)
        for layer in window.contentView!.subviews[0].layer!.sublayers ?? [] {
            if let c = (layer as? AVCaptureVideoPreviewLayer)?.connection, c.isVideoMirroringSupported {
                c.automaticallyAdjustsVideoMirroring = false; c.isVideoMirrored = true
            }
        }
        queue.async { self.session.startRunning() }
        show()
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput buffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let pixels = CMSampleBufferGetImageBuffer(buffer) else { return }
        let aspect = CGFloat(CVPixelBufferGetWidth(pixels)) / CGFloat(CVPixelBufferGetHeight(pixels))
        let request = VNDetectHumanHandPoseRequest()
        request.maximumHandCount = 2
        try? VNImageRequestHandler(cvPixelBuffer: pixels, options: [:]).perform([request])
        var found: [Joints] = []
        for observation in request.results ?? [] {
            guard let all = try? observation.recognizedPoints(.all) else { continue }
            let names: [VNHumanHandPoseObservation.JointName] = [.wrist, .thumbTip, .indexMCP, .indexPIP, .indexTip, .middleMCP, .middlePIP, .middleTip, .ringPIP, .ringTip, .littlePIP, .littleTip]
            let p = names.compactMap { n -> CGPoint? in
                guard let q = all[n], q.confidence > 0.3 else { return nil }
                return CGPoint(x: (1 - q.location.x) * aspect, y: 1 - q.location.y)   // mirror, and top-left origin
            }
            if p.count == names.count {
                found.append(Joints(wrist: p[0], thumbTip: p[1], indexMCP: p[2], indexPIP: p[3], indexTip: p[4], middleMCP: p[5],
                                    middlePIP: p[6], middleTip: p[7], ringPIP: p[8], ringTip: p[9], littlePIP: p[10], littleTip: p[11]))
            }
        }
        let time = CMSampleBufferGetPresentationTimeStamp(buffer).seconds
        DispatchQueue.main.async { self.handle(found, aspect: aspect, time: time) }
    }

    private func handle(_ found: [Joints], aspect: CGFloat, time: Double) {
        let hands = found.map { readHand($0, aspect: aspect, wasPinching: wasPinching) }
        wasPinching = hands.contains { $0.pose == .pinch }
        controller.update(hands, time: time).forEach { mac.perform($0) }
        let path = CGMutablePath(), box = dots.bounds
        for j in found {
            for p in [j.wrist, j.thumbTip, j.indexMCP, j.indexTip, j.middleTip, j.ringTip, j.littleTip] {
                path.addEllipse(in: CGRect(x: p.x / aspect * box.width - 3, y: (1 - p.y) * box.height - 3, width: 6, height: 6))
            }
        }
        dots.path = path
        show(hands.map { $0.pose.rawValue }.joined(separator: " + "))
    }

    private func show(_ seen: String = "") {
        if !AXIsProcessTrusted() {
            status.stringValue = "Allow it in Privacy → Accessibility"; status.textColor = .systemOrange; return
        }
        status.stringValue = (controller.on ? "● ON" : "○ OFF — hold open palm") + (seen.isEmpty ? "" : "   " + seen)
        status.textColor = controller.on ? .systemGreen : .secondaryLabelColor
    }
}

@main
struct Main {
    static func main() {
        let app = NSApplication.shared, delegate = App()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        app.run()
    }
}
