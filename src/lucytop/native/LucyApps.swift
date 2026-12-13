import AppKit
import Foundation

let apps = NSWorkspace.shared.runningApplications.filter {
    $0.activationPolicy == .regular && !$0.isTerminated
}.map { app -> [String:String] in
    let state = !app.isFinishedLaunching ? "Starting" : app.isActive ? "Front" : app.isHidden ? "Hidden" : "Open"
    let bundle = app.bundleURL.flatMap { Bundle(url: $0) }
    return ["name": app.localizedName ?? app.bundleIdentifier ?? "Unknown",
            "id": app.bundleIdentifier ?? "", "pid": String(app.processIdentifier),
            "path": app.bundleURL?.path ?? "", "exe": app.executableURL?.path ?? "",
            "version": bundle?.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "",
            "state":state]
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:apps))
