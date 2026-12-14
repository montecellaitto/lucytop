"""The `apps` indexer (design 26 §4.3): one hard doc per application bundle, kind "app", from its Contents/Info.plist
(read through the guard, parsed with plistlib): name, bundle id, version, category, document types, URL schemes, the
minimum macOS, copyright and the permission prompts it declares. Bundles are found in knowledge.app_dirs (and one folder
level below, as /Applications/Utilities), never inside another bundle. Versioned by the bundle's version
(CFBundleShortVersionString+CFBundleVersion). bundles() is shared with the manuals indexer (Help Books)."""
import os
from pathlib import Path

import lucytop.knowledge.guard as lucy_guard
from lucytop.knowledge.indexers.base import chunk, folders, parse_plist, stopper


def bundles(stop=None):
    """Application bundle paths in knowledge.app_dirs and one folder below, sorted, each real bundle once."""
    stopped, real = stopper(stop), set()
    for root in folders("app_dirs"):
        queue = [(root, 0)]
        while queue and not stopped():
            folder, level = queue.pop(0)
            if lucy_guard.never(folder):
                continue
            try:
                with os.scandir(folder) as found:
                    names = sorted(e.name for e in found)
            except OSError:
                continue
            for name in names:
                path = os.path.join(folder, name)
                if lucy_guard.never(path) or os.path.islink(path) or not os.path.isdir(path):
                    continue
                if name.endswith(".app"):
                    key = os.path.realpath(path)
                    if key not in real and lucy_guard.path_text(path) is not None:
                        real.add(key)
                        yield path
                elif level == 0:
                    queue.append((path, 1))


def info(bundle):
    """The bundle's Info.plist as a dict (read through the guard). Raises Refused, OSError or ValueError."""
    data = parse_plist(lucy_guard.read(os.path.join(bundle, "Contents", "Info.plist")))
    if not isinstance(data, dict):
        raise ValueError("Info.plist is not a dictionary")
    return data


def _words(value):
    return [str(v) for v in (value if isinstance(value, (list, tuple)) else [value]) if v not in (None, "")]


class Apps:
    name, kind, hard = "apps", "app", True

    def discover(self, stop=None, report=None):
        for bundle in bundles(stop):
            try:
                plist = info(bundle)
            except lucy_guard.Refused:
                continue
            except Exception:   # any read or parse failure is this bundle's error (counted when read() retries it)
                yield {"id": f"app:{bundle}", "ref": bundle, "version": None, "path": bundle}   # read() reports it
                continue
            yield {"id": f"app:{bundle}", "ref": bundle, "path": bundle, "info": plist,
                   "version": f"{plist.get('CFBundleShortVersionString', '')}+{plist.get('CFBundleVersion', '')}"}

    def read(self, src):
        plist = src.get("info") or info(src["path"])
        name = str(plist.get("CFBundleDisplayName") or plist.get("CFBundleName") or Path(src["path"]).stem)
        lines = [f"{name} (application)", f"Path: {src['path']}"]
        for label, key in (("Bundle id", "CFBundleIdentifier"), ("Version", "CFBundleShortVersionString"),
                           ("Build", "CFBundleVersion"), ("Category", "LSApplicationCategoryType"),
                           ("Minimum macOS", "LSMinimumSystemVersion"), ("Get info", "CFBundleGetInfoString"),
                           ("Copyright", "NSHumanReadableCopyright")):
            if plist.get(key):
                lines.append(f"{label}: {plist[key]}")
        for kind in plist.get("CFBundleDocumentTypes") or []:
            if isinstance(kind, dict):
                exts = ", ".join("."+e for e in _words(kind.get("CFBundleTypeExtensions")))
                utis = ", ".join(_words(kind.get("LSItemContentTypes")))
                lines.append(f"Document type: {kind.get('CFBundleTypeName', '')} {exts} {utis}".rstrip())
        schemes = [s for t in plist.get("CFBundleURLTypes") or [] if isinstance(t, dict) for s in _words(t.get("CFBundleURLSchemes"))]
        if schemes:
            lines.append("URL schemes: "+", ".join(f"{s}://" for s in schemes))
        for key in sorted(k for k in plist if isinstance(k, str) and k.endswith("UsageDescription")):
            lines.append(f"Asks for {key[2:-len('UsageDescription')] if key.startswith('NS') else key}: {plist[key]}")
        version = plist.get("CFBundleShortVersionString") or plist.get("CFBundleVersion") or ""
        return ({"kind": self.kind, "title": name[:200], "meta": {"bundle_id": str(plist.get("CFBundleIdentifier") or ""),
                                                                   "version": str(version)}},
                chunk(lucy_guard.clean("\n".join(lines))))
