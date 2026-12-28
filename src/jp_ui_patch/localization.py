"""Key-level FairyGUI XML overlay with Chinese fallback for untranslated keys."""
import xml.etree.ElementTree as ET


def _items(root):
    return [node for node in root if node.tag == "string" and node.attrib.get("name")]


def merge_fairygui_xml(cn_xml, jp_xml):
    cn_root = ET.fromstring(cn_xml)
    jp_root = ET.fromstring(jp_xml)
    jp_map = {node.attrib["name"]: (node.text or "") for node in _items(jp_root)}
    cn_nodes = _items(cn_root)
    if not cn_nodes or not jp_map:
        raise ValueError("语言 XML 为空或结构异常")
    missing = []
    for node in cn_nodes:
        jp = jp_map.get(node.attrib["name"])
        if jp:
            node.text = jp
        else:
            missing.append(node.attrib["name"])
    # If every current CN key exists in the JP pack, preserve the official JP
    # document byte-for-byte (including its BOM/declaration/comments).
    if not missing:
        return jp_xml, {
            "cn_keys": len(cn_nodes),
            "jp_keys": len(jp_map),
            "translated": len(cn_nodes),
            "fallback": 0,
        }
    body = ET.tostring(cn_root, encoding="utf-8", xml_declaration=True)
    return b"\xef\xbb\xbf" + body, {
        "cn_keys": len(cn_nodes),
        "jp_keys": len(jp_map),
        "translated": len(cn_nodes) - len(missing),
        "fallback": missing[:50],
    }
