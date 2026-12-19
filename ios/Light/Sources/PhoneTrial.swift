#if DEBUG
import CoreImage
import Foundation
import WebKit

/// Explicitly opted-in real-device QA. Never replace a person's pairing or use their cookies.
/// The test image visits the same parser as the camera. No network settings or trust decisions here.
enum PhoneTrial {
    static let id: UUID? = {
        let env = ProcessInfo.processInfo.environment
        guard env["VIV_VOICE_PROOF"] == "1", let value = env["VIV_TEST_PROFILE"] else { return nil }
        return UUID(uuidString: value)
    }()
    static var preferences: UserDefaults {
        guard let id else { return .standard }
        return UserDefaults(suiteName: "viv-phone-trial-" + id.uuidString)!
    }

    @MainActor static func store() -> WKWebsiteDataStore {
        guard let id else { return .default() }
        return WKWebsiteDataStore(forIdentifier: id)
    }

    static var cleaning: Bool {
        id != nil && ProcessInfo.processInfo.environment["VIV_TEST_CLEANUP"] == "1"
    }

    @MainActor static func removeTrial() async {
        guard cleaning, let id else { return }
        let suite = "viv-phone-trial-" + id.uuidString
        preferences.removePersistentDomain(forName: suite)
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: .zero, configuration: config)
        defer { web.stopLoading() }
        do {
            try await WKWebsiteDataStore.remove(forIdentifier: id)
            for name in ["PhoneTrial.png", "PhoneTrial.wav", "VoiceProof/receipt.jsonl",
                         "VoiceProof/agent-1.caf", "VoiceProof/agent-2.caf", "PhoneTrial.log"] {
                let file = URL.cachesDirectory.appending(path: name)
                if FileManager.default.fileExists(atPath: file.path) { try FileManager.default.removeItem(at: file) }
            }
        } catch { note("trial cleanup failed") }
    }

    static func injectedScan() -> String? {
        guard id != nil, !cleaning else { return nil }
        let url = URL.cachesDirectory.appending(path: "PhoneTrial.png")
        guard let bytes = try? Data(contentsOf: url) else { note("launch without image"); return nil }
        defer { try? FileManager.default.removeItem(at: url) }
        guard let image = CIImage(data: bytes),
              let detector = CIDetector(ofType: CIDetectorTypeQRCode, context: nil, options: [CIDetectorAccuracy: CIDetectorAccuracyHigh]),
              let code = detector.features(in: image).first as? CIQRCodeFeature else { note("image unreadable"); return nil }
        return code.messageString
    }

    static var speech: URL? {
        guard id != nil, ProcessInfo.processInfo.environment["VIV_TEST_VOICE"] == "1" else { return nil }
        let url = URL.cachesDirectory.appending(path: "PhoneTrial.wav")
        return FileManager.default.fileExists(atPath: url.path) ? url : nil
    }

    static var duration: Int? {
        guard id != nil, let seconds = Int(ProcessInfo.processInfo.environment["VIV_TEST_END"] ?? ""),
              (10...120).contains(seconds) else { return nil }
        return seconds
    }

    @MainActor static func append(_ message: String) {
        let url = URL.cachesDirectory.appending(path: "PhoneTrial.log")
        let row = Data((Date.now.ISO8601Format() + " " + message + "\n").utf8)
        if !FileManager.default.fileExists(atPath: url.path) { try? row.write(to: url); return }
        guard let file = try? FileHandle(forWritingTo: url) else { return }
        defer { try? file.close() }
        _ = try? file.seekToEnd()
        try? file.write(contentsOf: row)
    }

    static func note(_ message: String) {
        if id != nil { Task { @MainActor in append(message) } }
    }
}
#endif
