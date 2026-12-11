"""XML namespaces shared by the Word and PowerPoint emitters."""
from __future__ import annotations

import xml.etree.ElementTree as ET

NSMAP = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "wpc": "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "w15": "http://schemas.microsoft.com/office/word/2012/wordml",
    "wp14": "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "o": "urn:schemas-microsoft-com:office:office",
    "v": "urn:schemas-microsoft-com:vml",
    "w10": "urn:schemas-microsoft-com:office:word",
    "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
}
for _prefix, _uri in NSMAP.items():
    ET.register_namespace(_prefix, _uri)

W, A, P, WP, WPC, WPS = (f"{{{NSMAP[k]}}}" for k in ("w", "a", "p", "wp", "wpc", "wps"))
R = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
RID = f"{{{NSMAP['r']}}}id"
WPC_URI = NSMAP["wpc"]
EMU_PER_PT = 12700


def emu(pt: float) -> int:
    return int(round(pt * EMU_PER_PT))


MC_IGNORABLE = f"{{{NSMAP['mc']}}}Ignorable"


def serialize(root: ET.Element) -> bytes:
    """Serialize ``root``, dropping ``mc:Ignorable`` prefixes whose namespace is no longer used."""
    if MC_IGNORABLE in root.attrib:
        used = set()
        for el in root.iter():
            used.add(el.tag.partition("}")[0].lstrip("{"))
            used.update(k.partition("}")[0].lstrip("{") for k in el.attrib if k.startswith("{"))
        keep = [p for p in root.attrib[MC_IGNORABLE].split() if NSMAP.get(p) in used]
        if keep:
            root.set(MC_IGNORABLE, " ".join(keep))
        else:
            del root.attrib[MC_IGNORABLE]
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
