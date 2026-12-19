import CryptoKit
import Foundation
import Security

/// The app checks the certificate chain and hostname for the paired Mac.
/// The selected trust anchor depends on the pairing method.
///
/// For a typed address, the phone must trust the certificate first. Removing the trusted
/// root from the phone also prevents this connection. When a pin exists, the app checks
/// the hostname and chain again using that root as the only anchor.
///
/// On first contact without a pin, use the final certificate in the chain accepted by the phone.
/// During manual pairing, the user checks the root fingerprint before trusting it and enters
/// the pairing code on the page (call/ui/app/pair).
///
/// A scanned code carries the root fingerprint and pairing code. Check the chain against
/// the advertised root alone, without installing a root on the phone.
/// The camera reads the fingerprint directly from the Mac screen.
public enum TrustDecision: Equatable {
    /// Trusted. `pin` is the root to keep from now on (the first connection only), else nil.
    case trusted(pin: Data?)
    case refused(TrustRefusal)
}

extension TrustDecision {
    public var isTrusted: Bool { if case .trusted = self { true } else { false } }
}

public enum TrustRefusal: Equatable {
    /// The phone itself does not trust this connection (its root not installed or not turned on, or a wrong name).
    case phoneRefused
    /// The certificate chain does not match the root pinned during pairing or
    /// the fingerprint supplied by the scanned code.
    case notTheRootPinned
}

public enum TrustPin {
    /// The phone's own check, for this name: its trusted roots (the system's and the ones the person turned on).
    public static func phoneTrusts(_ trust: SecTrust, host: String) -> Bool {
        SecTrustSetPolicies(trust, SecPolicyCreateSSL(true, host as CFString))
        return SecTrustEvaluateWithError(trust, nil)
    }

    /// The decision for a server's `trust` presented for `host`, with the root pinned at pairing (`pinned`, its DER
    /// bytes; nil before pairing). `phone` is the phone's own check (tests on a Mac pass their own).
    public static func decide(_ trust: SecTrust, host: String, pinned: Data?, scanned: Data? = nil,
                              phone: (SecTrust, String) -> Bool = phoneTrusts) -> TrustDecision {
        if let scanned {
            let presented = SecTrustCopyCertificateChain(trust) as? [SecCertificate] ?? []
            guard let root = presented.map({ SecCertificateCopyData($0) as Data }).first(where: { digest($0) == scanned }),
                  anchored(trust, host: host, root: root) else { return .refused(.notTheRootPinned) }
            return .trusted(pin: pinned == root ? nil : root)
        }
        guard phone(trust, host) else { return .refused(.phoneRefused) }
        guard let pinned else {
            guard let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
                  let root = chain.last else { return .refused(.phoneRefused) }
            return .trusted(pin: SecCertificateCopyData(root) as Data)
        }
        return anchored(trust, host: host, root: pinned) ? .trusted(pin: nil) : .refused(.notTheRootPinned)
    }

    /// A QR hint is only a second route if the *same* authenticated server certificate
    /// and anchor cover the other hostname as well. Never change the live challenge's policy.
    public static func alsoNames(_ host: String, trust: SecTrust, root: Data) -> Bool {
        guard let certificates = SecTrustCopyCertificateChain(trust) else { return false }
        var copy: SecTrust?
        guard SecTrustCreateWithCertificates(certificates, SecPolicyCreateSSL(true, host as CFString), &copy) == errSecSuccess,
              let copy else { return false }
        return anchored(copy, host: host, root: root)
    }

    /// The SHA-256 of a certificate's DER bytes: what the code on the Mac carries (call/phone.py fingerprint).
    public static func digest(_ der: Data) -> Data { Data(SHA256.hash(data: der)) }

    /// `trust` checked for `host` with `root` (DER) as its only anchor.
    static func anchored(_ trust: SecTrust, host: String, root der: Data) -> Bool {
        guard let root = SecCertificateCreateWithData(nil, der as CFData),
              SecTrustSetPolicies(trust, SecPolicyCreateSSL(true, host as CFString)) == errSecSuccess,
              SecTrustSetAnchorCertificates(trust, [root] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess else { return false }
        return SecTrustEvaluateWithError(trust, nil)
    }
}
