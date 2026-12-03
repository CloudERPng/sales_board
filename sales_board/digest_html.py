"""Email-safe HTML for the Sales Board digests.

Pure functions, no Frappe imports: every layout is nested tables with inline styles so Gmail, Outlook and
phone mail apps show the same thing. digest.py builds a context dict; render(ctx) returns the HTML.
"""
from html import escape

INK, MUTED, LINE, SOFT, PAGE, CARD = "#2A2133", "#6B6275", "#EFE6DE", "#F7F3EF", "#F4EFEA", "#FFFFFF"
GOOD, BAD, PALE = "#1E6E63", "#B23E26", "#B9A9C4"
FONT = "Arial, Helvetica, sans-serif"


def e(x):
	return escape("" if x is None else str(x))


SYMBOL, CURRENCY_CODE = "₦", "NGN"


def set_currency(symbol, code=None):
	"""Reporting currency for this build: symbol in front of every amount."""
	global SYMBOL, CURRENCY_CODE
	SYMBOL = symbol or "₦"
	CURRENCY_CODE = code or CURRENCY_CODE


def money(v, short=True):
	v = float(v or 0)
	if short and abs(v) >= 1_000_000_000:
		return f"{SYMBOL}{v / 1_000_000_000:,.3f}B"
	if short and abs(v) >= 1_000_000:
		return f"{SYMBOL}{v / 1_000_000:,.1f}M"
	return f"{SYMBOL}{v:,.0f}"


def num(v):
	return f"{float(v or 0):,.0f}"


def pct_text(v, dp=1):
	return f"{float(v or 0):.{dp}f}%"


def change(cur, prev, good_when_up=True, points=False, label=""):
	"""(text, colour) for a change against the comparison period; None when there is nothing to compare."""
	cur, prev = float(cur or 0), float(prev or 0)
	if points:
		d = cur - prev
		if abs(d) < 0.05:
			return ("no change" + label, MUTED)
		up = d > 0
		txt = f"{'▲' if up else '▼'} {abs(d):.1f} pts{label}"
	else:
		if not prev:
			return (None, MUTED) if not cur else ("new" + label, MUTED)
		d = (cur - prev) / prev * 100
		if abs(d) < 0.5:
			return ("no change" + label, MUTED)
		up = d > 0
		txt = f"{'▲' if up else '▼'} {abs(d):.0f}%{label}"
	return (txt, GOOD if up == good_when_up else BAD)


# ---------------------------------------------------------------- blocks

def _h2(title, intro=None):
	out = f'<div style="font-family:{FONT};font-size:17px;font-weight:bold;color:{INK};margin:0 0 6px">{e(title)}</div>'
	if intro:
		out += f'<div style="font-family:{FONT};font-size:14px;color:{INK};margin:0 0 10px;line-height:1.45">{intro}</div>'
	return out


def _section(inner, shaded=False):
	bg = f"background:#FBF8F5;border-top:1px solid {LINE};border-bottom:1px solid {LINE};" if shaded else ""
	return f'<tr><td style="padding:22px 28px;{bg}">{inner}</td></tr>'


def header(accent, kicker, headline, sub):
	return (f'<tr><td bgcolor="{accent}" style="background:{accent};padding:24px 28px;font-family:{FONT};color:#FFFFFF">'
		f'<div style="font-size:12px;letter-spacing:1px;text-transform:uppercase;opacity:0.85">{e(kicker)}</div>'
		f'<div style="font-size:24px;font-weight:bold;line-height:1.3;margin:6px 0">{e(headline)}</div>'
		f'<div style="font-size:14px;opacity:0.9">{e(sub)}</div></td></tr>')


def tiles(items):
	"""items: dicts with label, value, note, colour. Three per row."""
	rows = []
	for i in range(0, len(items), 3):
		cells = []
		for t in items[i:i + 3]:
			note = t.get("note") or ""
			cells.append(f'<td width="33%" valign="top" style="padding:5px"><table role="presentation" width="100%" '
				f'cellpadding="0" cellspacing="0" style="background:{SOFT};border-radius:8px"><tr><td style="padding:12px 14px;'
				f'font-family:{FONT}"><div style="font-size:12px;color:{MUTED}">{e(t["label"])}</div>'
				f'<div style="font-size:21px;font-weight:bold;color:{INK};margin:2px 0">{e(t["value"])}</div>'
				f'<div style="font-size:12px;font-weight:bold;color:{t.get("colour") or MUTED}">{e(note) or "&nbsp;"}</div>'
				f'</td></tr></table></td>')
		while len(cells) < 3:
			cells.append('<td width="33%"></td>')
		rows.append("<tr>" + "".join(cells) + "</tr>")
	return (f'<tr><td style="padding:18px 23px 6px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
		f'{"".join(rows)}</table></td></tr>')


def attention(items):
	if not items:
		return _section(_h2("Needs your attention") +
			f'<div style="font-family:{FONT};font-size:14px;color:{GOOD}">Nothing urgent today.</div>')
	rows = "".join(
		f'<tr><td style="padding:0 0 8px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
		f'style="border:1px solid #EADFD6;border-radius:8px"><tr><td width="34" valign="top" style="padding:12px 0 12px 14px">'
		f'<div style="width:22px;height:22px;line-height:22px;border-radius:11px;background:{BAD};color:#FFFFFF;'
		f'font-family:{FONT};font-size:12px;font-weight:bold;text-align:center">{i + 1}</div></td>'
		f'<td style="padding:12px 14px 12px 8px;font-family:{FONT};font-size:14px;line-height:1.45;color:{INK}">{t}</td>'
		f'</tr></table></td></tr>' for i, t in enumerate(items))
	return _section(_h2("Needs your attention") +
		f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows}</table>')


def compare_bars(title, intro, rows, accent):
	"""rows: (label, value, text, highlight). Horizontal bars, longest = 100%."""
	top = max([float(r[1] or 0) for r in rows] + [1])
	out = ""
	for label, value, text, hl in rows:
		w = max(int(round(float(value or 0) / top * 100)), 1)
		colour = accent if hl else PALE
		out += (f'<tr><td width="80" style="padding:4px 8px 4px 0;font-family:{FONT};font-size:12px;color:{MUTED}">{e(label)}</td>'
			f'<td style="padding:4px 0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
			f'style="background:{LINE};border-radius:4px"><tr><td width="{w}%" height="14" bgcolor="{colour}" '
			f'style="background:{colour};border-radius:4px;font-size:1px;line-height:1px">&nbsp;</td>'
			f'{"<td></td>" if w < 100 else ""}</tr></table></td>'
			f'<td width="80" align="right" style="padding:4px 0 4px 8px;font-family:{FONT};font-size:12px;font-weight:bold;'
			f'color:{INK}">{e(text)}</td></tr>')
	return _section(_h2(title, intro) + f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{out}</table>',
		shaded=True)


def column_bars(title, intro, rows, accent, height=110):
	"""rows: (label, value, text, highlight). Vertical bars."""
	top = max([float(r[1] or 0) for r in rows] + [1])
	cells_val, cells_bar, cells_lab = "", "", ""
	for label, value, text, hl in rows:
		h = max(int(round(float(value or 0) / top * height)), 2)
		colour = accent if hl else PALE
		cells_val += (f'<td align="center" valign="bottom" style="padding:0 3px;font-family:{FONT};font-size:10px;'
			f'font-weight:bold;color:{INK}">{e(text)}</td>')
		cells_bar += (f'<td align="center" valign="bottom" style="padding:0 3px"><table role="presentation" width="100%" '
			f'cellpadding="0" cellspacing="0"><tr><td height="{h}" bgcolor="{colour}" style="background:{colour};'
			f'border-radius:4px 4px 0 0;font-size:1px;line-height:1px">&nbsp;</td></tr></table></td>')
		cells_lab += (f'<td align="center" style="padding:4px 3px 0;font-family:{FONT};font-size:11px;color:{MUTED}">'
			f'{e(label)}</td>')
	table = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="table-layout:fixed">'
		f'<tr>{cells_val}</tr><tr>{cells_bar}</tr><tr>{cells_lab}</tr></table>')
	return _section(_h2(title, intro) + table, shaded=True)


def split_bar(parts):
	"""parts: (share %, colour). One stacked bar."""
	cells = "".join(f'<td width="{max(int(round(p)), 1)}%" height="14" bgcolor="{c}" style="background:{c};font-size:1px;'
		f'line-height:1px">&nbsp;</td>' for p, c in parts if p > 0)
	return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:4px 0 12px;'
		f'border-radius:4px"><tr>{cells}</tr></table>')


def table(title, intro, headers, rows, note=None, shaded=False, pre=""):
	"""rows: lists of cells; a cell is text or a dict {text, colour, bold, sub, swatch}. First column left aligned."""
	th = "".join(f'<th align="{"left" if i == 0 else "right"}" style="padding:6px 0;font-family:{FONT};font-size:12px;'
		f'font-weight:normal;color:{MUTED}">{e(h)}</th>' for i, h in enumerate(headers))
	body = ""
	for r in rows:
		tds = ""
		for i, c in enumerate(r):
			c = c if isinstance(c, dict) else {"text": c}
			txt = e(c.get("text"))
			if c.get("bold"):
				txt = f"<b>{txt}</b>"
			if c.get("swatch"):
				txt = (f'<span style="display:inline-block;width:10px;height:10px;border-radius:2px;'
					f'background:{c["swatch"]};margin-right:6px"></span>' + txt)
			if c.get("sub"):
				txt += f'<br><span style="font-size:11px;color:{MUTED}">{e(c["sub"])}</span>'
			colour = c.get("colour") or INK
			tds += (f'<td align="{"left" if i == 0 else "right"}" style="padding:7px 0 7px {0 if i == 0 else 8}px;'
				f'font-family:{FONT};font-size:13px;color:{colour};border-top:1px solid {LINE}">{txt}</td>')
		body += f"<tr>{tds}</tr>"
	if not rows:
		body = (f'<tr><td colspan="{len(headers)}" style="padding:8px 0;font-family:{FONT};font-size:13px;color:{MUTED};'
			f'border-top:1px solid {LINE}">No activity in this period.</td></tr>')
	foot = (f'<div style="font-family:{FONT};font-size:12px;color:{MUTED};margin-top:8px;line-height:1.45">{e(note)}</div>'
		if note else "")
	return _section(_h2(title, intro) + pre + f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
		f'<tr>{th}</tr>{body}</table>' + foot, shaded=shaded)


def cards(title, items):
	"""items: (kicker, name, detail). Three across."""
	cells = "".join(f'<td width="33%" valign="top" style="padding:5px"><table role="presentation" width="100%" cellpadding="0" '
		f'cellspacing="0" style="border:1px solid #EADFD6;border-radius:8px"><tr><td style="padding:12px 14px;font-family:{FONT}">'
		f'<div style="font-size:12px;color:{MUTED}">{e(k)}</div><div style="font-size:14px;font-weight:bold;color:{INK};'
		f'margin:4px 0">{e(n)}</div><div style="font-size:12px;color:{MUTED}">{e(d)}</div></td></tr></table></td>'
		for k, n, d in items)
	return _section(_h2(title) + f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
		f'style="margin:0 -5px"><tr>{cells}</tr></table>')


def attachment(fname, detail):
	return _section(f'<table role="presentation" cellpadding="0" cellspacing="0"><tr><td width="56" valign="middle">'
		f'<div style="width:44px;height:54px;line-height:54px;border-radius:6px;background:{SOFT};border:1px solid #EADFD6;'
		f'text-align:center;font-family:{FONT};font-size:11px;font-weight:bold;color:{GOOD}">XLSX</div></td>'
		f'<td style="font-family:{FONT};font-size:14px;line-height:1.45;color:{INK}"><b>{e(fname)}</b><br>'
		f'<span style="color:{MUTED}">{e(detail)}</span></td></tr></table>', shaded=True)


def notice(text):
	return (f'<tr><td style="padding:12px 28px;background:#FFF4E5;font-family:{FONT};font-size:13px;color:#7A4A00;'
		f'line-height:1.45">{e(text)}</td></tr>')


def button(text, url, accent):
	return (f'<tr><td style="padding:8px 28px 24px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
		f'<tr><td align="center" bgcolor="{accent}" style="background:{accent};border-radius:8px">'
		f'<a href="{e(url)}" style="display:block;padding:14px;font-family:{FONT};font-size:15px;font-weight:bold;'
		f'color:#FFFFFF;text-decoration:none">{e(text)}</a></td></tr></table></td></tr>')


def health(score, reasons, url):
	colour = GOOD if score >= 85 else "#9A6B12" if score >= 65 else BAD
	why = "; ".join(reasons) if reasons else "No gaps found in the data."
	return (f'<tr><td style="padding:16px 28px;background:#FBF8F5;border-top:1px solid {LINE};font-family:{FONT};font-size:13px;'
		f'color:{INK};line-height:1.5"><b style="color:{colour}">Data health {score}/100.</b> '
		f'<span style="color:{MUTED}">{e(why)}</span> <a href="{e(url)}" style="color:{INK}">What this means</a></td></tr>')


def render(ctx):
	"""ctx: subject_line, accent, preheader, header (kicker, headline, sub), blocks (HTML rows), footer, settings_url.

	Returns the email body only (no <html> wrapper): Frappe's mailer wraps it in the site's email template.
	"""
	a = ctx["accent"]
	pre = (f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">{e(ctx.get("preheader"))}</div>'
		if ctx.get("preheader") else "")
	return (f'{pre}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{PAGE}" '
		f'style="background:{PAGE}"><tr><td align="center" style="padding:20px 10px">'
		f'<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px">'
		f'<tr><td><table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{CARD}" '
		f'style="background:{CARD};border-radius:12px;overflow:hidden">'
		+ header(a, *ctx["header"]) + "".join(ctx["blocks"]) +
		f'</table></td></tr><tr><td align="center" style="padding:16px 12px;font-family:{FONT};font-size:11px;color:{MUTED};'
		f'line-height:1.6">{e(ctx["footer"])}<br><a href="{e(ctx["settings_url"])}" style="color:{MUTED}">Email settings</a>'
		f'</td></tr></table></td></tr></table>')


def wrap_page(title, body):
	"""A standalone page around render()'s output, for previews."""
	return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
		f'content="width=device-width,initial-scale=1"><title>{e(title)}</title></head>'
		f'<body style="margin:0;padding:0;background:{PAGE}">{body}</body></html>')
