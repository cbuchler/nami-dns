# Graph Report - nami-dns  (2026-12-21)

## Corpus Check
- 9 files · ~10,124 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 1 file(s) not represented in the graph (top: .desktop 1)

## Summary
- 256 nodes · 688 edges · 9 communities (8 shown, 1 thin omitted)
- Extraction: 99% EXTRACTED · 1% INFERRED · 0% AMBIGUOUS · INFERRED: 8 edges (avg confidence: 0.85)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Plugin
- Editor
- editor.py
- TestDoH
- bar
- stamp
- DNS for namiOS
- dns.py
- Wizard

## God Nodes (most connected - your core abstractions)
1. `TestDoH` - 40 edges
2. `Editor` - 40 edges
3. `start_doh()` - 28 edges
4. `main()` - 25 edges
5. `manage_session()` - 23 edges
6. `session_file()` - 21 edges
7. `Wizard` - 18 edges
8. `stamp()` - 17 edges
9. `doh_menu()` - 16 edges
10. `label()` - 15 edges

## Surprising Connections (you probably didn't know these)
- `execute()` --calls--> `Error`  [EXTRACTED]
  test_doh.py → dns.py
- `fail_aaaa()` --calls--> `Error`  [EXTRACTED]
  test_doh.py → dns.py
- `inspect_link()` --calls--> `link_servers()`  [EXTRACTED]
  editor.py → dns.py
- `inspect_link()` --calls--> `session_file()`  [EXTRACTED]
  editor.py → dns.py
- `inspect_link()` --calls--> `relay_info()`  [EXTRACTED]
  editor.py → dns.py

## Import Cycles
- None detected.

## Communities (9 total, 1 thin omitted)

### Community 0 - "Plugin"
Cohesion: 0.10
Nodes (19): active(), apply(), boot_id(), equal(), Error, launch(), main(), nm() (+11 more)

### Community 1 - "Editor"
Cohesion: 0.13
Nodes (5): label(), describe(), button(), Editor, finished()

### Community 2 - "editor.py"
Cohesion: 0.08
Nodes (9): Choice, emblem(), picture(), Selector, application(), apply_colors(), Cancelled, Job (+1 more)

### Community 3 - "TestDoH"
Cohesion: 0.14
Nodes (9): finish_doh(), manage_session(), relay_info(), session_file(), transport_status(), unit_name(), TestDoH, execute() (+1 more)

### Community 4 - "bar"
Cohesion: 0.25
Nodes (7): about, bar, click, every, icon, run, name

### Community 5 - "stamp"
Cohesion: 0.11
Nodes (13): addresses(), custom_provider(), doh_menu(), endpoint(), fallback_status(), group_by_family(), link_versions(), provider_details() (+5 more)

### Community 6 - "DNS for namiOS"
Cohesion: 0.33
Nodes (5): DNS for namiOS, DNS over HTTPS, Local installation, Saved DNS profiles, Use

### Community 7 - "dns.py"
Cohesion: 0.09
Nodes (20): check_transports(), first_working(), choose(), confirm_dialog(), dialog(), fallback_address(), has_answer(), link_servers() (+12 more)

## Knowledge Gaps
- **1 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Editor` connect `Editor` to `Wizard`, `editor.py`?**
  _High betweenness centrality (0.160) - this node is a cross-community bridge._
- **Should `Plugin` be split into smaller, more focused modules?**
  _Cohesion score 0.10084033613445378 - nodes in this community are weakly interconnected._
- **Why does `TestDoH` connect `TestDoH` to `Plugin`, `Wizard`, `stamp`, `dns.py`?**
  _High betweenness centrality (0.103) - this node is a cross-community bridge._
- **Should `Editor` be split into smaller, more focused modules?**
  _Cohesion score 0.1321353065539112 - nodes in this community are weakly interconnected._
- **Why does `Wizard` connect `Wizard` to `editor.py`, `dns.py`?**
  _High betweenness centrality (0.076) - this node is a cross-community bridge._
- **Should `editor.py` be split into smaller, more focused modules?**
  _Cohesion score 0.07563025210084033 - nodes in this community are weakly interconnected._
- **Should `TestDoH` be split into smaller, more focused modules?**
  _Cohesion score 0.13825757575757575 - nodes in this community are weakly interconnected._