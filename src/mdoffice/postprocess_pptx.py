"""PPTX post-processing: reassemble planned slides, explicit geometry, native diagram groups."""
from __future__ import annotations

import copy
import mimetypes
import posixpath
import re
import xml.etree.ElementTree as ET

from mermaid_ooxml.scene_pptx import scene_group

from .reference_pptx import A, CT, P, read_package, write_package, xml

EMU = 12700


def transform(parent, x, y, w, h, tag=A + "xfrm"):
    t = ET.SubElement(parent, tag)
    ET.SubElement(t, A + "off", {"x": str(round(x)), "y": str(round(y))})
    ET.SubElement(t, A + "ext", {"cx": str(max(1, round(w))), "cy": str(max(1, round(h)))})
    return t


def font_size(body, size, code=False, mono="Consolas"):
    for para in body.iter(A + "p"):
        pr = para.find(A + "pPr")
        if pr is None:
            pr = ET.Element(A + "pPr")
            para.insert(0, pr)
        for tag in ("lnSpc", "spcBef", "spcAft"):
            for old in pr.findall(A + tag):
                pr.remove(old)
        # Explicit spacing: the same estimate the paginator uses.
        for index, (tag, value) in enumerate((("lnSpc", round(size*(125 if code else 128))), ("spcBef", 0), ("spcAft", 400 if not code else 0))):
            s = ET.Element(A + tag)
            ET.SubElement(s, A + "spcPts", {"val": str(value)})
            pr.insert(index, s)
        default = pr.find(A + "defRPr")
        if default is None:
            default = ET.SubElement(pr, A + "defRPr")
        default.set("sz", str(round(size*100)))
    for run in body.iter(A + "r"):
        pr = run.find(A + "rPr")
        if pr is None:
            pr = ET.Element(A + "rPr")
            run.insert(0, pr)
        pr.set("sz", str(round(size*100)))
        if code or any("Courier" in n.get("typeface", "") for n in pr.findall(A + "latin")):
            for old in pr.findall(A + "latin"):
                pr.remove(old)
            ET.SubElement(pr, A + "latin", {"typeface": mono})
        elif pr.find(A + "latin") is None:
            ET.SubElement(pr, A + "latin", {"typeface": "+mn-lt"})  # theme body font


def postprocess_pptx(path, reference, jobs, plan, *, area, list_style=None, scale_for=None, lang="en-US",
                     mono="Consolas"):
    """Reassemble Pandoc's one-block-per-slide output into the planned slides.

    ``area`` is the content area (x, y, w, h) in EMU; ``scale_for(scene)`` returns the largest
    scale a diagram may use (flowcharts may grow, other scenes are laid out for the slide)."""
    AREA = area
    parts, ref = read_package(path), read_package(reference)
    actual = sum(bool(re.fullmatch(r"ppt/slides/slide\d+\.xml", n)) for n in parts)
    if actual != len(plan) + 1:
        raise ValueError(f"Pandoc produced {actual} slides for {len(plan)} fragments; reassembly would be unsafe.")
    media = 0
    for name in list(parts):
        if re.fullmatch(r"ppt/(slideLayouts|slideMasters)/_rels/[^/]+\.rels", name):
            base = posixpath.dirname(posixpath.dirname(name))
            for rel in ET.fromstring(parts[name]):
                if rel.get("TargetMode") == "External":
                    continue
                target = posixpath.normpath(posixpath.join(base, rel.get("Target")))
                if target.startswith("ppt/media/") and target not in parts and target in ref:
                    parts[target] = ref[target]
                    media += 1
    content = ET.fromstring(parts["[Content_Types].xml"])
    extensions = {n.get("Extension") for n in content if n.tag == CT + "Default"}
    for name in parts:
        if name.startswith("ppt/media/"):
            ext = name.rsplit(".", 1)[-1]
            if ext not in extensions:
                mime = mimetypes.guess_type(name)[0]
                if not mime:
                    raise ValueError(f"unknown media type: {name}")
                ET.SubElement(content, CT + "Default", {"Extension": ext, "ContentType": mime})
                extensions.add(ext)
    parts["[Content_Types].xml"] = xml(content)
    from .pptx import wrapped_lines
    found = set()
    groups = {}
    removed = set()
    for number, item in enumerate(plan, 2):
        name = f"ppt/slides/slide{number}.xml"
        root = ET.fromstring(parts[name])
        tree = root.find(".//" + P + "spTree")
        x, y, w, h = AREA[0], item["y"]*EMU, AREA[2], item["height"]*EMU
        size, kind = item["size"], item["kind"]
        shapes = []
        for shape in list(tree):
            ph = shape.find(".//" + P + "ph")
            if ph is not None and ph.get("type") in {"title", "ctrTitle", "subTitle"}:
                continue
            if shape.tag not in {P + "sp", P + "graphicFrame", P + "pic"}:
                continue
            text = "".join(t.text or "" for t in shape.iter(A + "t"))
            if text in jobs:
                scene = jobs[text]
                shape = scene_group(scene, 100, (x, y, w, h), max_scale=scale_for(scene) if scale_for else 1.0,
                                    lang=lang, mono_font=mono)
                found.add(text)
            elif shape.tag == P + "graphicFrame":
                tbl = shape.find(".//" + A + "tbl")
                widths = [int(c.get("w")) / EMU for c in tbl.find(A + "tblGrid")]
                # Pandoc may use another width: normalise the grid to the content area.
                total = sum(widths)
                widths = [v*w/EMU/total for v in widths]
                for col, width in zip(tbl.find(A + "tblGrid"), widths):
                    col.set("w", str(round(width*EMU)))
                heights = []
                for row in tbl.findall(A + "tr"):
                    lines = []
                    for cell, width in zip(row.findall(A + "tc"), widths):
                        body = cell.find(A + "txBody")
                        font_size(body, size, mono=mono)
                        for paragraph in body.iter(A + "p"):
                            paragraph.find(A + "pPr/" + A + "lnSpc/" + A + "spcPts").set("val", str(round(size*121)))
                            paragraph.find(A + "pPr/" + A + "spcAft/" + A + "spcPts").set("val", "0")
                        value = "".join(t.text or "" for t in body.iter(A + "t"))
                        lines.append(wrapped_lines(value, size, width-12))
                        pr = cell.find(A + "tcPr")
                        if pr is None:
                            pr = ET.SubElement(cell, A + "tcPr")
                        pr.attrib.update(marT="25400", marB="25400", marL="76200", marR="76200")
                        body.find(A + "bodyPr").attrib.update(tIns="0", bIns="0", lIns="0", rIns="0")
                    height = (max(lines, default=1)*size*1.21+5.5)*EMU
                    row.set("h", str(round(height)))
                    heights.append(height)
                set_geometry(shape, x, y, w, sum(heights))
            elif shape.tag == P + "pic":
                xf = shape.find("./" + P + "spPr/" + A + "xfrm")
                ext = xf.find(A + "ext")
                iw, ih = int(ext.get("cx")), int(ext.get("cy"))
                factor = min(w/iw, max(1,h-24*EMU)/ih)
                set_geometry(shape, x+(w-iw*factor)/2, y, iw*factor, ih*factor)
            else:
                body = shape.find(P + "txBody")
                if body is None:
                    continue
                if list_style is not None:
                    old_style = body.find(A + "lstStyle")
                    if old_style is not None:
                        body.remove(old_style)
                    body.insert(1, copy.deepcopy(list_style))
                font_size(body, size, kind == "CodeBlock", mono)
                bp = body.find(A + "bodyPr")
                bp.attrib.update(wrap="square", anchor="t", lIns="0", rIns="0", tIns="0", bIns="0")
                for old in list(bp):
                    if old.tag in {A + "spAutoFit", A + "normAutofit", A + "noAutofit"}:
                        bp.remove(old)
                ET.SubElement(bp, A + "noAutofit")
                set_geometry(shape, x, y, w, h)
                # The image's alt text becomes a caption below the image.
                if tree.find(P + "pic") is not None:
                    font_size(body, 12, mono=mono)
                    set_geometry(shape, x, y+h-24*EMU, w, 24*EMU)
            # The explicit position replaces the placeholder's inherited geometry.
            for nv in shape.findall(".//" + P + "nvPr"):
                for ph in nv.findall(P + "ph"):
                    nv.remove(ph)
            shapes.append(shape)
        relname = f"ppt/slides/_rels/slide{number}.xml.rels"
        rels = ET.fromstring(parts[relname])
        if item["group"] not in groups:
            for old in list(tree):
                if old.tag in {P + "sp", P + "graphicFrame", P + "pic"}:
                    ph = old.find(".//" + P + "ph")
                    if ph is None or ph.get("type") not in {"title", "ctrTitle", "subTitle"}:
                        tree.remove(old)
            groups[item["group"]] = (name, root, tree, relname, rels)
        anchor, dest_root, dest_tree, dest_relname, dest_rels = groups[item["group"]]
        if anchor != name:
            removed.update((name, relname))
            mapping = {}
            for rel in rels:
                if rel.get("Type", "").endswith(("/slideLayout", "/notesSlide")):
                    if rel.get("Type", "").endswith("/notesSlide"):
                        note = posixpath.normpath(posixpath.join("ppt/slides", rel.get("Target")))
                        removed.update((note, posixpath.dirname(note)+"/_rels/"+posixpath.basename(note)+".rels"))
                    continue
                used_ids = {r.get("Id") for r in dest_rels}
                index = 1
                while f"rId{index}" in used_ids:
                    index += 1
                rid = f"rId{index}"
                mapping[rel.get("Id")] = rid
                rel = copy.deepcopy(rel)
                rel.set("Id", rid)
                dest_rels.append(rel)
            for shape in shapes:
                for el in shape.iter():
                    for attr, value in list(el.attrib.items()):
                        if attr.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}") and value in mapping:
                            el.set(attr, mapping[value])
        for shape in shapes:
            # Shapes and connectors inside groups get slide-unique ids too.
            next_id = max(int(n.get("id", "0")) for n in dest_root.iter(P + "cNvPr")) + 1
            ids = {}
            for prop in shape.iter(P + "cNvPr"):
                ids[prop.get("id")] = str(next_id)
                prop.set("id", str(next_id))
                next_id += 1
            for tag in (A + "stCxn", A + "endCxn"):
                for conn in shape.iter(tag):
                    conn.set("id", ids[conn.get("id")])
            dest_tree.append(shape)
    for name, root, tree, relname, rels in groups.values():
        parts[name], parts[relname] = xml(root), xml(rels)
    # Drop the temporary fragments from the slide list and from the package.
    presentation = ET.fromstring(parts["ppt/presentation.xml"])
    rels = ET.fromstring(parts["ppt/_rels/presentation.xml.rels"])
    drop_ids = set()
    for rel in list(rels):
        target = posixpath.normpath(posixpath.join("ppt", rel.get("Target")))
        if target in removed:
            drop_ids.add(rel.get("Id"))
            rels.remove(rel)
    rid_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    lst = presentation.find(P + "sldIdLst")
    for el in list(lst):
        if el.get(rid_attr) in drop_ids:
            lst.remove(el)
    parts["ppt/presentation.xml"], parts["ppt/_rels/presentation.xml.rels"] = xml(presentation), xml(rels)
    for name in removed:
        parts.pop(name, None)
    content = ET.fromstring(parts["[Content_Types].xml"])
    for el in list(content):
        if el.get("PartName", "").lstrip("/") in removed:
            content.remove(el)
    parts["[Content_Types].xml"] = xml(content)
    if "docProps/app.xml" in parts:
        app = ET.fromstring(parts["docProps/app.xml"])
        for el in app.iter():
            if el.tag.endswith("}Slides"):
                el.text = str(len(groups)+1)
        parts["docProps/app.xml"] = xml(app)
    if found != set(jobs):
        raise ValueError(f"diagrams not placed: {sorted(set(jobs)-found)}")
    write_package(path, parts)
    return {"slides": len(groups)+1, "native_diagrams": len(found), "restored_media": media}


def set_geometry(shape, x, y, w, h):
    """Explicit geometry for a text box, table or picture (EMU)."""
    parent = shape if shape.tag == P + "graphicFrame" else shape.find(P + "spPr")
    tag = P + "xfrm" if shape.tag == P + "graphicFrame" else A + "xfrm"
    for old in parent.findall(tag):
        parent.remove(old)
    xf = transform(parent, x, y, w, h, tag)
    parent.remove(xf)
    parent.insert(1 if shape.tag == P + "graphicFrame" else 0, xf)
