"""Read MediaWiki article blocks and table grids in document order."""


def _article_root(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one(".mw-parser-output") or soup.select_one("#mw-content-text") or soup
    for node in root.select("script, style, nav, link, .mw-editsection, .mw-collapsible-toggle, "
                            ".toc, #toc, .breadcrumb, .navbox, .ranger-navbox, .navigation-not-searchable, "
                            "table.tabs, .druid-title, .mw-cite-backlink"):
        node.decompose()
    for node in root.select("[hidden]"):
        # Some Wiki templates hide populated rows in collapsible tables.
        # Preserve the source grid so the display can distinguish zero from blank.
        if node.name != "table" and node.find_parent("table") is None and node.find("table") is None:
            node.decompose()
    for br in root.find_all("br"):
        br.replace_with("\n")
    return root


def extract(html):
    tables, unsupported = _table_nodes(_article_root(html))
    return list(tables.values()), unsupported


def _table_nodes(root):
    # Key by node identity: two identical tables can occupy different positions.
    out, section, unsupported = {}, "数据", 0
    for el in root.find_all(["h2", "h3", "h4", "table"]):
        if el.name != "table":
            section = el.get_text(" ", strip=True).replace("[编辑]", "").strip() or section
            continue
        if el.find_parent("table") or any(c in " ".join(el.get("class", [])) for c in ("navbox", "tabs")):
            continue
        if len(out) >= 64:
            unsupported += 1
            continue
        rows, headers, origins, occupied = [], [], [], {}
        bad = bool(el.find("table"))
        trs = [r for r in el.find_all("tr") if r.find_parent("table") is el]
        try:
            if len(trs) > 500:
                raise ValueError("oversize table")
            for ri, tr in enumerate(trs):
                ci = 0
                for cell in tr.find_all(["th", "td"], recursive=False):
                    while (ri, ci) in occupied:
                        ci += 1
                    rs = int(cell.get("rowspan", 1)); cs = int(cell.get("colspan", 1))
                    if not 1 <= rs <= len(trs)-ri or not 1 <= cs <= 16 or ci+cs > 16:
                        raise ValueError("unsupported span")
                    value = cell.get_text(" ", strip=True)
                    if not value and cell.find("img"):
                        # Image-only values are not empty fields. Keep readable
                        # alternatives, or explicitly refer readers to the source.
                        value = " / ".join(img.get("alt") or img.get("title") or "图片（见原文）"
                                           for img in cell.find_all("img"))
                    if len(value) > 500:
                        value = value[:500] + "…"; bad = True
                    for rr in range(ri, ri+rs):
                        for cc in range(ci, ci+cs):
                            if (rr, cc) in occupied:
                                raise ValueError("overlapping spans")
                            occupied[rr, cc] = (value, cell.name == "th", [ri, ci])
                    ci += cs
            width = max((c for r, c in occupied), default=-1)+1
            for ri in range(len(trs)):
                row = [occupied.get((ri,c), ("",False,None)) for c in range(width)]
                rows.append([x[0] for x in row]); headers.append([x[1] for x in row]); origins.append([x[2] for x in row])
        except (ValueError, TypeError):
            bad = True
        if bad:
            unsupported += 1
        if not rows:
            continue
        caption = el.find("caption", recursive=False)
        title = caption.get_text(" ", strip=True) if caption else ""
        if not title and "enemy-attack-stats" in el.get("class", []):
            box = el.find_parent(class_="biome-box")
            heading = box.find(class_="MPheading", recursive=False) if box else None
            title = heading.get_text(" ", strip=True) if heading else ""
        kind = "key_value" if "table-weapon-stats" in el.get("class", []) and width == 2 else "grid"
        out[id(el)] = {"section":section, "title":title, "kind":kind,
                       "rows":rows, "headers":headers, "origins":origins, "position":len(out), "unsupported":bad}
    return out, unsupported


def read_article(html, text_limit):
    """Return ordered prose, infobox fields and references to the parsed tables."""
    from bs4 import Comment, NavigableString
    from .table_display import has_value

    root = _article_root(html)
    tables, unsupported = _table_nodes(root)
    lead = root.select_one(".druid-main-image img, .pi-image img, .infobox img")
    thumb = (lead.get("data-src") or lead.get("src")) if lead else None
    blocks = []
    chars = 0
    truncated = False

    def add(kind, text):
        nonlocal chars, truncated
        text = " ".join(text.split())
        if not has_value(text):
            return
        remaining = text_limit - chars
        if len(text) > remaining:
            truncated = True
        if remaining > 0:
            blocks.append((kind, text[:remaining]))
            chars += min(remaining, len(text))

    flow = {"main", "article", "aside", "section", "div", "p", "blockquote", "figure", "figcaption",
            "h1", "h2", "h3", "h4", "h5", "h6", "dl", "dt", "dd", "ul", "ol", "li",
            "pre", "table", "details", "summary", "hr"}
    headings = {"h1", "h2", "h3", "h4", "h5", "h6", "dt", "summary"}

    def visit(node):
        nonlocal chars, truncated
        tag = node.name
        classes = node.get("class", ())
        if tag == "table":
            table = tables.get(id(node))
            if table is not None:
                blocks.append(("table", table["position"]))
        elif "druid-row" in classes:
            label = node.select_one(".druid-label")
            value = node.select_one(".druid-data")
            if label and value:
                content = value.get_text(" ", strip=True)
                if not has_value(content):
                    content = " / ".join(img["alt"].strip() for img in value.select("img[alt]") if img["alt"].strip())
                if has_value(content):
                    add("field", label.get_text(strip=True) + "：" + content)
        elif "druid-section-container" in classes:
            start = len(blocks)
            previous = chars, truncated
            children(node)
            if all(kind == "heading" for kind, _ in blocks[start:]):
                del blocks[start:]
                chars, truncated = previous
        elif ("MPheading" in classes and "biome-box" in node.parent.get("class", ())
              and node.parent.find("table", class_="enemy-attack-stats")):
            # The table parser already owns this attack's caption, even when
            # all of its data is empty and the display omits the entire table.
            return
        elif tag in headings or "druid-section" in classes:
            add("heading", node.get_text())
        elif tag in ("p", "blockquote", "pre", "figcaption"):
            add("quote" if tag == "blockquote" else "text", node.get_text())
        elif tag in ("ul", "ol"):
            try:
                start = int(node.get("start", 1))
            except (TypeError, ValueError):
                start = 1
            for number, item in enumerate(node.find_all("li", recursive=False), start):
                first = len(blocks)
                visit(item)
                if len(blocks) > first and blocks[first][0] == "text":
                    marker = f"{number}. " if tag == "ol" else "• "
                    blocks[first] = ("item", marker + blocks[first][1])
        else:
            children(node)

    def children(node):
        # Templates mix inline prose and block elements in the same container.
        inline = []
        for child in node.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                inline.append(str(child))
            elif child.name in flow:
                add("text", "".join(inline))
                inline.clear()
                visit(child)
            else:
                inline.append(child.get_text())
        add("text", "".join(inline))

    visit(root)
    return {"blocks": blocks, "tables": list(tables.values()), "unsupported_tables": unsupported,
            "thumb": thumb, "prose_truncated": truncated}
