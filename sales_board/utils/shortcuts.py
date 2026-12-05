"""Workspace shortcuts for Sales Board.

Run with bench, not the console:

    bench --site trust.clouderp.one execute sales_board.utils.shortcuts.report
    bench --site trust.clouderp.one execute sales_board.utils.shortcuts.add_country_shortcut

Both are safe to re-run. Nothing is written unless something is actually missing.
"""

import json

import frappe

LABEL = "Country Performance"
URL = "/country_board"
WORKSPACE_HINTS = ({"label": "Sales Board"}, {"name": "Sales Board"},
	{"module": "Sales Board", "public": 1})


def find_workspace():
	for flt in WORKSPACE_HINTS:
		name = frappe.db.get_value("Workspace", flt, "name")
		if name:
			return name
	return None


def _state(doc):
	has_row = any((s.url or "") == URL or (s.label or "") == LABEL for s in doc.shortcuts)
	content = json.loads(doc.content or "[]")
	has_block = any(b.get("type") == "shortcut" and (b.get("data") or {}).get("shortcut_name") == LABEL
		for b in content)
	return has_row, has_block, content


def _no_workspace():
	print("No Sales Board workspace on this site. Public workspaces here:")
	for w in frappe.get_all("Workspace", filters={"public": 1}, fields=["name", "label", "module"]):
		print("   {0}  |  {1}  |  {2}".format(w.name, w.label, w.module))


def report():
	"""Say what is there now and what would change. Writes nothing."""
	ws = find_workspace()
	if not ws:
		_no_workspace()
		return
	doc = frappe.get_doc("Workspace", ws)
	has_row, has_block, _ = _state(doc)
	print("Workspace      : {0}  (module {1})".format(doc.name, doc.module))
	print("Shortcut record: {0}".format("present" if has_row else "MISSING, would be added"))
	print("Tile on page   : {0}".format("present" if has_block else "MISSING, would be added"))
	if has_row and has_block:
		print("\nNothing to do.")
	else:
		print("\nTo add it:")
		print("  bench --site {0} execute sales_board.utils.shortcuts.add_country_shortcut".format(
			frappe.local.site))


def add_country_shortcut():
	"""Add the Country Performance shortcut to the Sales Board workspace, once."""
	ws = find_workspace()
	if not ws:
		_no_workspace()
		return
	doc = frappe.get_doc("Workspace", ws)
	has_row, has_block, content = _state(doc)
	print("Workspace: {0}  (module {1})".format(doc.name, doc.module))

	if has_row and has_block:
		print("Shortcut already present. Nothing to do.")
		return

	if not has_row:
		doc.append("shortcuts", {"type": "URL", "url": URL, "label": LABEL, "color": "Purple"})
		print("  shortcut record added")

	if not has_block:
		block = {"id": frappe.generate_hash(length=10), "type": "shortcut",
			"data": {"shortcut_name": LABEL, "col": 4}}
		last = -1
		for i, b in enumerate(content):
			if b.get("type") == "shortcut":
				last = i
		if last >= 0:
			content.insert(last + 1, block)
		elif content and content[0].get("type") == "header":
			content.insert(1, block)
		else:
			content.insert(0, block)
		doc.content = json.dumps(content)
		print("  tile added to the page")

	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.commit()
	frappe.clear_cache()
	print("Saved.")

	if doc.module == "Sales Board" and frappe.conf.get("developer_mode"):
		try:
			from frappe.modules.export_file import export_to_files
			export_to_files(record_list=[["Workspace", doc.name]], record_module="Sales Board")
			print("Workspace also written back into the app folder, so it travels with git.")
		except Exception as e:
			print("Not exported to the app folder ({0}). Run this on each site instead.".format(e))
	else:
		print("Not exported to the app folder (developer mode off, or workspace owned by another module).")
		print("Run this on each site after pulling.")


def remove_country_shortcut():
	"""Undo add_country_shortcut, if you ever want it gone."""
	ws = find_workspace()
	if not ws:
		_no_workspace()
		return
	doc = frappe.get_doc("Workspace", ws)
	doc.shortcuts = [s for s in doc.shortcuts if (s.url or "") != URL and (s.label or "") != LABEL]
	for i, s in enumerate(doc.shortcuts):
		s.idx = i + 1
	content = [b for b in json.loads(doc.content or "[]")
		if not (b.get("type") == "shortcut" and (b.get("data") or {}).get("shortcut_name") == LABEL)]
	doc.content = json.dumps(content)
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.commit()
	frappe.clear_cache()
	print("Removed.")
