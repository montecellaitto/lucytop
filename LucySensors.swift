// Discovers audio and camera hardware and reports, as JSON, which devices are in use and by which processes.
// Read-only: it queries CoreAudio and CoreMediaIO properties and changes nothing.
//   {"devices":[{"kind":"microphone|speaker|camera","id":N,"name":S,"running":B,"default":B}],
//    "processes":[{"pid":N,"bundle":S,"input":B,"output":B,"devices":[N]}]}
import CoreAudio
import CoreMediaIO
import Foundation

func addr(_ s: AudioObjectPropertySelector, _ sc: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
  AudioObjectPropertyAddress(mSelector: s, mScope: sc, mElement: kAudioObjectPropertyElementMain) }
func u32(_ id: AudioObjectID, _ s: AudioObjectPropertySelector) -> UInt32 {
  var a = addr(s); var v: UInt32 = 0; var sz = UInt32(4); AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &v); return v }
func text(_ id: AudioObjectID, _ s: AudioObjectPropertySelector) -> String {
  var a = addr(s); var v: Unmanaged<CFString>? = nil; var sz = UInt32(MemoryLayout<CFString?>.size)
  guard AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &v) == noErr, let s = v?.takeRetainedValue() else { return "" }
  return s as String }
func ids(_ id: AudioObjectID, _ s: AudioObjectPropertySelector) -> [AudioObjectID] {
  var a = addr(s); var sz: UInt32 = 0
  guard AudioObjectGetPropertyDataSize(id, &a, 0, nil, &sz) == noErr, sz > 0 else { return [] }
  var out = [AudioObjectID](repeating: 0, count: Int(sz) / 4)
  return AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &out) == noErr ? out : [] }
func streams(_ d: AudioObjectID, _ scope: AudioObjectPropertyScope) -> Bool {
  var a = addr(kAudioDevicePropertyStreams, scope); var sz: UInt32 = 0
  return AudioObjectGetPropertyDataSize(d, &a, 0, nil, &sz) == noErr && sz > 0 }

let system = AudioObjectID(kAudioObjectSystemObject)
let defaultIn = u32(system, kAudioHardwarePropertyDefaultInputDevice)
let defaultOut = u32(system, kAudioHardwarePropertyDefaultOutputDevice)
var devices: [[String: Any]] = []
for d in ids(system, kAudioHardwarePropertyDevices) {
  let name = text(d, kAudioObjectPropertyName)
  if name.isEmpty { continue }
  let running = u32(d, kAudioDevicePropertyDeviceIsRunningSomewhere) == 1
  if streams(d, kAudioObjectPropertyScopeInput) {
    devices.append(["kind": "microphone", "id": Int(d), "name": name, "running": running, "default": d == defaultIn]) }
  if streams(d, kAudioObjectPropertyScopeOutput) {
    devices.append(["kind": "speaker", "id": Int(d), "name": name, "running": running, "default": d == defaultOut]) }
}

var processes: [[String: Any]] = []
for p in ids(system, kAudioHardwarePropertyProcessObjectList) {
  let input = u32(p, kAudioProcessPropertyIsRunningInput) == 1
  let output = u32(p, kAudioProcessPropertyIsRunningOutput) == 1
  if !input && !output { continue }
  processes.append(["pid": Int(u32(p, kAudioProcessPropertyPID)), "bundle": text(p, kAudioProcessPropertyBundleID),
                    "input": input, "output": output, "devices": ids(p, kAudioProcessPropertyDevices).map { Int($0) }])
}

func cmio(_ s: Int) -> CMIOObjectPropertyAddress {
  CMIOObjectPropertyAddress(mSelector: CMIOObjectPropertySelector(s), mScope: CMIOObjectPropertyScope(kCMIOObjectPropertyScopeGlobal),
                            mElement: CMIOObjectPropertyElement(kCMIOObjectPropertyElementMain)) }
var listAddr = cmio(kCMIOHardwarePropertyDevices); var size: UInt32 = 0; var used: UInt32 = 0
CMIOObjectGetPropertyDataSize(CMIOObjectID(kCMIOObjectSystemObject), &listAddr, 0, nil, &size)
var cams = [CMIOObjectID](repeating: 0, count: Int(size) / 4)
CMIOObjectGetPropertyData(CMIOObjectID(kCMIOObjectSystemObject), &listAddr, 0, nil, size, &used, &cams)
for c in cams {
  var runAddr = cmio(kCMIODevicePropertyDeviceIsRunningSomewhere); var running: UInt32 = 0
  CMIOObjectGetPropertyData(c, &runAddr, 0, nil, 4, &used, &running)
  var nameAddr = cmio(kCMIOObjectPropertyName); var name: Unmanaged<CFString>? = nil
  CMIOObjectGetPropertyData(c, &nameAddr, 0, nil, UInt32(MemoryLayout<CFString?>.size), &used, &name)
  devices.append(["kind": "camera", "id": Int(c), "name": (name?.takeRetainedValue() as String?) ?? "Camera",
                  "running": running == 1, "default": false])
}

let data = try! JSONSerialization.data(withJSONObject: ["devices": devices, "processes": processes], options: [.sortedKeys])
FileHandle.standardOutput.write(data)
