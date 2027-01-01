// Network.framework enables Apple peer Wi-Fi. Each service carries one existing
// protocol intact. The phone authenticates HTTPS/WSS and LiveKit authenticates
// ICE and DTLS. A service name is a locator, never a credential.
import Foundation
import Network
import SystemConfiguration

#if canImport(FoundationModels)
import FoundationModels

// A separate, local use of the signed helper. No network services or shared dialogue.
if CommandLine.arguments.dropFirst() == ["--listener"] {
    guard #available(macOS 26, *), SystemLanguageModel.default.isAvailable else { exit(1) }
    Task.detached {
        let rules = """
        A voice assistant is talking. While it talks, the human says something short. Classify their intent in their own language.
        listening: the human reacts to a statement and wants nothing. A hum, laugh, exclamation or brief agreement can mean they are following along.
        interrupting: the human explicitly asks for a change, a pause, silence or an answer. The assistant must stop.
        other: the assistant was asking a question, or the intent is unclear.

        """
        let kind = DynamicGenerationSchema(name: "Kind", anyOf: ["listening", "interrupting", "other"])
        guard let schema = try? GenerationSchema(root: kind, dependencies: []) else { exit(1) }
        let options = GenerationOptions(sampling: .greedy, maximumResponseTokens: 8)
        func warmEnding() -> LanguageModelSession {
            let rules = """
            Classify the human's utterance. Output one letter. Understand the human in their own language.
            A: the human is listening and reacting with a brief sound, laughter, agreement, understanding, surprise or interest.
            B: the human interrupts to ask for something, stop the assistant, disagree, correct something, or answer a question. Use B for all requests to pause, all commands and all disagreements, even if only one word, in any language.
            """
            let ending = LanguageModelSession(instructions: rules)
            ending.prewarm(promptPrefix: Prompt("Assistant: "))
            return ending
        }
        var session = LanguageModelSession(instructions: rules)
        session.prewarm(promptPrefix: Prompt("Assistant: "))
        var ending = warmEnding()
        while let line = readLine() {
            if line.isEmpty {
                session.prewarm(promptPrefix: Prompt("Assistant: "))
                ending.prewarm(promptPrefix: Prompt("Assistant: "))
                continue
            }
            let parts = line.split(separator: "\t")
            let prompt = parts.joined(separator: "\n")
            func classify(_ model: LanguageModelSession) async -> String? {
                try? await model.respond(to: prompt, schema: schema, includeSchemaInPrompt: false, options: options)
                    .content.jsonString
            }
            let near = line.hasPrefix("\t\t")
            if near {
                let options = GenerationOptions(sampling: .greedy, maximumResponseTokens: 3)
                let answer = try? await ending.respond(to: prompt, options: options)
                print(answer?.content.trimmingCharacters(in: .whitespacesAndNewlines) == "A" ? "resume" : "turn")
            } else if !line.hasPrefix("\t") && parts.first?.last == "?" {
                print("unsure")  // A hum can answer this question or follow a story that asks one. The mind decides.
            } else {
                switch await classify(session) {
                case "\"listening\"": print("resume")
                case "\"interrupting\"":
                    let check = rules + "If the assistant asks the human a question, the label is always other.\n"
                    let second = await classify(LanguageModelSession(instructions: check))
                    print(second == "\"interrupting\"" ? "turn" : "unsure")
                default: print("unsure")
                }
            }
            fflush(stdout)
            if near { ending = warmEnding() }
            else { session = LanguageModelSession(instructions: rules) }
        }
        exit(0)
    }
    dispatchMain()
}
#endif

// Peer Wi-Fi can also use infrastructure Wi-Fi. Accept it only while the Mac's
// selected IPv4 service owns the saved address and no second Wi-Fi radio is up.
// Never guess a BSD interface name. Ordinary LAN calls work independently.
private enum HomeWiFi {
    static func allows(primary: String?, active: [String: [String]], address: String?) -> Bool {
        guard let primary, let address, !address.isEmpty, active.count == 1 else { return false }
        return active[primary]?.contains(address) == true
    }

    static func current() -> Bool {
        let global = SCDynamicStoreCopyValue(nil, "State:/Network/Global/IPv4" as CFString) as? [String: Any]
        guard let list = SCNetworkInterfaceCopyAll() as? [SCNetworkInterface] else { return false }
        var active = [String: [String]]()
        for item in list where SCNetworkInterfaceGetInterfaceType(item) == kSCNetworkInterfaceTypeIEEE80211 {
            guard let name = SCNetworkInterfaceGetBSDName(item) as String? else { return false }
            let base = "State:/Network/Interface/\(name)/"
            let ip = SCDynamicStoreCopyValue(nil, (base + "IPv4") as CFString) as? [String: Any]
            if ip != nil || SCDynamicStoreCopyValue(nil, (base + "IPv6") as CFString) != nil {
                active[name] = ip?["Addresses"] as? [String] ?? []
            }
        }
        return allows(primary: global?["PrimaryInterface"] as? String, active: active,
                      address: ProcessInfo.processInfo.environment["VX_NEARBY_ADDRESS"])
    }
}

#if NEARBY_PROOF
// Diagnostic builds only. Count bytes accepted by the other socket in each
// three-second window. A scoped endpoint identifies AWDL when available.
// No names, addresses, payloads or service identifiers enter the log.
private final class Traffic: @unchecked Sendable {
    static let shared = Traffic()
    private var totals: [String: (received: Int, sent: Int)] = [:]

    func route(_ role: String, _ path: NWPath) -> String {
        let selected = path.remoteEndpoint?.interface ?? path.localEndpoint?.interface
        let awdl = selected.map { String($0.name.hasPrefix("awdl")) } ?? "unknown"
        return "\(role) wifi=\(path.usesInterfaceType(.wifi)) wired=\(path.usesInterfaceType(.wiredEthernet)) awdl=\(awdl)"
    }

    func count(_ path: String, incoming: Bool, bytes: Int) {
        if totals.isEmpty {
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [self] in
                for (key, value) in totals {
                    let line = "\(Date.now.ISO8601Format()) nearby \(key) fromPhone=\(value.received) toPhone=\(value.sent)\n"
                    FileHandle.standardError.write(Data(line.utf8))
                }
                totals.removeAll()
            }
        }
        if incoming { totals[path, default: (0, 0)].received += bytes }
        else { totals[path, default: (0, 0)].sent += bytes }
    }
}
#endif

private final class Stream: @unchecked Sendable {
    let phone: NWConnection
    let local: NWConnection
    let closed: () -> Void
    private var finished = false
    private let datagram: Bool
    private var lastPacket = DispatchTime.now()
    #if NEARBY_PROOF
    private var route: String?
    func measure(_ role: String) {
        phone.pathUpdateHandler = { [weak self] path in self?.route = Traffic.shared.route(role, path) }
    }
    #endif

    init(_ phone: NWConnection, _ port: NWEndpoint.Port, datagram: Bool, closed: @escaping () -> Void) {
        self.phone = phone
        self.datagram = datagram
        self.local = NWConnection(host: .ipv4(.loopback), port: port, using: datagram ? .udp : .tcp)
        self.closed = closed
    }

    func start() {
        phone.stateUpdateHandler = { [self] state in
            switch state {
            case .ready:
                guard let path = phone.currentPath, path.usesInterfaceType(.wifi), HomeWiFi.current() else { return close() }
                #if NEARBY_PROOF
                phone.pathUpdateHandler?(path)
                #endif
                local.start(queue: .main)
            case .failed, .cancelled: close()
            default: break
            }
        }
        local.stateUpdateHandler = { [self] state in
            switch state {
            case .ready:
                if datagram {
                    expire()
                    packet(phone, local)
                    packet(local, phone)
                } else {
                    copy(phone, local)
                    copy(local, phone)
                }
            case .failed, .cancelled: close()
            default: break
            }
        }
        phone.start(queue: .main)
        DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self] in
            if let self, self.local.state != .ready { self.close() }
        }
    }

    private func expire() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in
            guard let self, !finished else { return }
            if lastPacket + 30 < .now() { close() } else { expire() }
        }
    }

    // One datagram per receive and send. No accumulation or replay across flows.
    private func packet(_ source: NWConnection, _ destination: NWConnection) {
        guard !finished else { return }
        source.receiveMessage { [self] bytes, _, complete, error in
            guard !finished else { return }
            guard let bytes, !bytes.isEmpty, complete, error == nil else { return close() }
            lastPacket = .now()
            destination.send(content: bytes, completion: .contentProcessed { [self] sent in
                #if NEARBY_PROOF
                if sent == nil, let route { Traffic.shared.count(route, incoming: source === phone, bytes: bytes.count) }
                #endif
                if sent != nil { close() } else { packet(source, destination) }
            })
        }
    }

    private func close() {
        guard !finished else { return }
        finished = true
        phone.stateUpdateHandler = nil
        local.stateUpdateHandler = nil
        phone.cancel()
        local.cancel()
        closed()
    }

    // One read and write at a time in each direction, including the last bytes.
    private func copy(_ source: NWConnection, _ destination: NWConnection) {
        source.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [self] bytes, _, end, error in
            guard let bytes, !bytes.isEmpty else { return close() }
            destination.send(content: bytes, completion: .contentProcessed { [self] sent in
                #if NEARBY_PROOF
                if sent == nil, let route { Traffic.shared.count(route, incoming: source === phone, bytes: bytes.count) }
                #endif
                if sent != nil || end || error != nil { close() } else { copy(source, destination) }
            })
        }
    }
}

// All callbacks share the main queue. Losing a service withdraws the entire
// announcement so the parent process can restart a complete set.
private final class Services: @unchecked Sendable {
    var listeners = [NWListener]()
    var registered = Set<String>()
    var streams = [String: Int]()

    func add(_ role: String, to port: NWEndpoint.Port) throws {
        let name = "vl-\(arguments[1])-\(role)"
        let datagram = role == "datagram"
        let params = datagram ? NWParameters.udp : NWParameters.tcp
        params.includePeerToPeer = true
        params.acceptLocalOnly = true
        params.prohibitedInterfaceTypes = [.wiredEthernet, .cellular, .loopback]
        let listener = try NWListener(using: params)
        var service = NWListener.Service(name: name, type: datagram ? "_viventium._udp" : "_viventium._tcp", domain: "local.")
        service.noAutoRename = true
        listener.service = service
        listener.newConnectionHandler = { [self] connection in
            guard streams[name, default: 0] < 16 else { return connection.cancel() }
            streams[name, default: 0] += 1
            let stream = Stream(connection, port, datagram: datagram) { self.streams[name, default: 0] -= 1 }
            #if NEARBY_PROOF
            if ProcessInfo.processInfo.environment["BENCH_NEARBY_PROOF"] == "1" { stream.measure(role) }
            #endif
            stream.start()
        }
        listener.stateUpdateHandler = { [self] state in
            switch state {
            case .ready: announce()
            case .failed, .cancelled: exit(1)
            case .waiting where announced: exit(1)
            default: break
            }
        }
        listener.serviceRegistrationUpdateHandler = { [self] change in
            guard case let .add(.service(found, _, _, _)) = change, found == name else { exit(1) }
            registered.insert(name)
            announce()
        }
        listeners.append(listener)
        listener.start(queue: .main)
    }

    private var announced = false
    private func announce() {
        guard !announced, registered.count == roles.count, listeners.allSatisfy({ $0.state == .ready }) else { return }
        announced = true
        FileHandle.standardOutput.write(Data("ready\n".utf8))
    }
}

let arguments = CommandLine.arguments
let roles = arguments.count == 3 ? ["datagram"] : ["page", "call", "media"]
#if NEARBY_CHECK
precondition(HomeWiFi.allows(primary: "primary", active: ["primary": ["10.1.2.3"]], address: "10.1.2.3"))
precondition(!HomeWiFi.allows(primary: "wired", active: ["guest": ["10.1.2.3"]], address: "10.1.2.3"))
precondition(!HomeWiFi.allows(primary: "primary", active: ["primary": ["10.1.2.3"], "guest": []], address: "10.1.2.3"))
precondition(!HomeWiFi.allows(primary: "primary", active: ["primary": ["10.1.2.4"]], address: "10.1.2.3"))
print("Wi-Fi checks passed")
#else
guard HomeWiFi.current() else { exit(1) }
guard (arguments.count == 3 || arguments.count == 5), arguments[1].utf8.count == 32,
      arguments[1].utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { exit(2) }
// stdin is a private pipe held only by the doors process. Its death, including
// SIGKILL, closes the listeners and every active stream immediately.
DispatchQueue.global().async {
    _ = FileHandle.standardInput.availableData
    exit(0)
}
private let services = Services()
for (role, value) in zip(roles, arguments.dropFirst(2)) {
    guard let number = UInt16(value), number > 0, role != "datagram" || number >= 1024, let port = NWEndpoint.Port(rawValue: number) else { exit(2) }
    do { try services.add(role, to: port) } catch { exit(1) }
}
dispatchMain()
#endif
