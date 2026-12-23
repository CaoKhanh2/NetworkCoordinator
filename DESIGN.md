---
name: NetworkCoordinator
description: Slate Dark - a compact, terminal-adjacent network dashboard for one expert user.
colors:
  slate-night: "#0F172A"
  slate-panel: "#1E293B"
  slate-rule: "#334155"
  slate-edge: "#64748B"
  field-ink: "#0B1220"
  snow: "#F8FAFC"
  mist: "#94A3B8"
  dim-slate: "#64748B"
  signal-emerald: "#10B981"
  signal-amber: "#F59E0B"
  signal-rose: "#F43F5E"
  rose-text: "#FB7185"
  primary-hover: "#E2E8F0"
  primary-pressed: "#CBD5E1"
  chip-pressed: "#475569"
  terminal-black: "#090D16"
  terminal-ink: "#E2E8F0"
  log-cyan: "#22D3EE"
  log-blue: "#60A5FA"
  log-violet: "#A78BFA"
  log-emerald: "#34D399"
typography:
  headline:
    fontFamily: "Segoe UI, sans-serif"
    fontSize: "12pt"
    fontWeight: 700
  title:
    fontFamily: "Segoe UI, sans-serif"
    fontSize: "10pt"
    fontWeight: 700
  body:
    fontFamily: "Segoe UI, sans-serif"
    fontSize: "9pt"
    fontWeight: 400
  data:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "10pt"
    fontWeight: 400
  log:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "9pt"
    fontWeight: 400
  label:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "8pt"
    fontWeight: 700
rounded:
  none: "0px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "14px"
components:
  button-primary:
    backgroundColor: "{colors.snow}"
    textColor: "{colors.slate-night}"
    rounded: "{rounded.none}"
    padding: "7px 16px"
  button-primary-hover:
    backgroundColor: "{colors.primary-hover}"
    textColor: "{colors.slate-night}"
  button-primary-disabled:
    backgroundColor: "{colors.slate-rule}"
    textColor: "{colors.dim-slate}"
  button-danger:
    backgroundColor: "{colors.slate-panel}"
    textColor: "{colors.rose-text}"
    rounded: "{rounded.none}"
    padding: "7px 14px"
  button-secondary:
    backgroundColor: "{colors.slate-panel}"
    textColor: "{colors.snow}"
    rounded: "{rounded.none}"
    padding: "6px 12px"
  button-secondary-hover:
    backgroundColor: "{colors.slate-rule}"
  launcher-chip:
    backgroundColor: "{colors.slate-panel}"
    textColor: "{colors.snow}"
    rounded: "{rounded.none}"
    padding: "6px 10px"
  card:
    backgroundColor: "{colors.slate-panel}"
    textColor: "{colors.snow}"
    rounded: "{rounded.none}"
    padding: "12px 14px"
  input:
    backgroundColor: "{colors.field-ink}"
    textColor: "{colors.snow}"
    rounded: "{rounded.none}"
    padding: "4px"
  terminal:
    backgroundColor: "{colors.terminal-black}"
    textColor: "{colors.terminal-ink}"
    typography: "{typography.log}"
    padding: "8px 10px"
---

# Design System: NetworkCoordinator

## Overview

**Creative North Star: "The Night Shift Console"**

A small instrument panel that lives beside an IDE all day. It speaks only when something matters: the window is a quiet field of deep slate, and color is spent almost entirely on network state. One glance at the banner answers the only question that counts, "can I launch a tool through CUS right now?", and everything below it is evidence for that answer.

The system is dense and flat, closer to a terminal than to a web dashboard. Surfaces separate by tone and a single hairline, never by shadow. Data that a person compares or copies (IPs, SSIDs, ports, the egress result) is set in monospace so it scans like log output; prose and controls stay in the Windows UI face so the window still feels native. Built with Tkinter and `ttk` "clam" only (stdlib), so every visual idea has to survive without radii, shadows, gradients or animation.

**Key Characteristics:**
- Deep slate canvas with one elevated tone for cards, the dock and controls.
- State color (emerald / amber / rose) is the only saturated color outside the log.
- Monospace for every value a person reads character by character.
- Square corners and 1px rules; depth comes from tone, not shadow.
- Compact: works at 680 x 620 next to an editor.

## Colors

Cool slate neutrals carrying three signal colors; the terminal adds a small set of log hues.

### Primary
- **Snow** (snow): the primary action fill ("Start serve mode") and all primary text. A near-white button on a dark field is the strongest mark in the window, so it is used for exactly one action.

### Secondary
- **Signal Emerald** (signal-emerald): "ready" everywhere: banner dot and border tint, proxy pills that are on, the ADMIN pill, a correct SSID, a successful egress check, checked checkboxes.
- **Signal Amber** (signal-amber): partial or checking states: wrong SSID, one proxy down, the default route on the CUS adapter, warnings in the log, NO ADMIN.
- **Signal Rose** (signal-rose): stopped or error; used for the banner dot, banner border and the Stop button outline only. Rose as small text is too dim (about 3.9:1), so text uses **Rose Text** (rose-text) instead.

### Neutral
- **Slate Night** (slate-night): the window canvas.
- **Slate Panel** (slate-panel): cards, the Launch dock, secondary buttons and chips.
- **Slate Rule** (slate-rule): 1px card and dock outlines, hover fill for chips, the disabled primary fill.
- **Slate Edge** (slate-edge): borders that define a control (inputs, combobox, secondary buttons); at least 3:1 against Slate Panel.
- **Field Ink** (field-ink): input and combobox wells, a step darker than the canvas.
- **Mist** (mist): secondary text: field keys, card subtitles, the run status, "Launch via CUS".
- **Dim Slate** (dim-slate): disabled text only.

### Terminal
- **Terminal Black** (terminal-black) with **Terminal Ink** (terminal-ink) for the log pane and the selected notebook tab.
- Log prefixes: **Log Cyan** `[gui]`, **Log Blue** `[coord]`, **Log Violet** `[cust]`, **Log Emerald** `[proxy]`/`[httpproxy]`, Mist for `[browser]`/`[netdetect]`. Addresses and ports render in pure white; warning lines amber, error lines Rose Text, separator lines Slate Rule.

### Named Rules
**The Signal Budget Rule.** Emerald, amber and rose mean network state and nothing else. Never use them for decoration, branding or emphasis.

**The Words Too Rule.** Every state color travels with a word ("on"/"off", "ADMIN"/"NO ADMIN", the headline). Color is never the only signal.

**The Twelve Percent Rule.** Tinted backgrounds (pills, the admin badge) are the state color at 12% over the surface. Stronger tints push pill text below 4.5:1. The banner uses 14% over the canvas with Snow text.

## Typography

**UI Font:** Segoe UI (Windows system face)
**Data Font:** Cascadia Mono (falls back to Consolas)

**Character:** The native UI face keeps controls and prose feeling at home on Windows; the monospace carries anything that is copied, compared or logged.

### Hierarchy
- **Headline** (700, 12pt): the status banner sentence only.
- **Title** (700, 10pt): card titles ("Corporate LAN", "CUS (Wi-Fi: VH_P1_CUST)"); primary and danger button labels use 9pt bold.
- **Body** (400, 9pt): labels, keys, buttons, run status, warnings.
- **Data** (400, 10pt mono): IPs, SSIDs, adapter names, the egress result.
- **Log** (400, 9pt mono): the terminal pane.
- **Label** (700, 8pt mono): the ADMIN pill; proxy pills use 9pt regular mono.

### Named Rules
**The Copyable Value Rule.** If a person might type it into another tool (an IP, port, SSID, adapter name), set it in the data font.

## Layout

A single column at a 12px window gutter, read top to bottom in task order: status banner, the two network cards side by side (equal width), the egress row, the proxy controls, the Launch dock, the collapsible Settings, then the tabbed terminal, which takes all remaining height. Sections are 10px apart, with 14px before the proxy controls to mark the shift from status to action. Card interiors use 14px horizontal and 12px vertical padding; related controls sit 4-8px apart and groups 12-16px apart. The window opens at 760 x 680 and must still work at its 680 x 620 minimum: long values wrap inside their card (190px for values, 150px for the run status) instead of pushing buttons off the row.

## Elevation & Depth

Flat. There are no shadows anywhere; Tkinter cannot draw them and the system does not fake them. Depth is two tonal steps (Slate Night canvas, Slate Panel surfaces) plus a 1px Slate Rule outline on cards and the dock. Input wells go one step darker (Field Ink) to read as recessed.

### Named Rules
**The Tone Not Shadow Rule.** To lift something, move it one tonal step and give it a 1px rule. Never add a drop shadow, glow or gradient.

## Shapes

Square corners throughout (0px); `ttk` clam and `tk` widgets have no radius, and the system leans into it rather than imitating rounded cards with images. Pills are padded rectangles, not capsules. The only curved form is the status dot.

## Components

### Buttons
- **Shape:** square (0px), flat; clam's bevels are removed by matching light/dark colors to the fill.
- **Primary ("Start serve mode"):** Snow fill, Slate Night bold label, 7px 16px padding. Hover lightens to primary-hover, pressed to primary-pressed. Disabled keeps a visible Slate Rule fill with Dim Slate text, so "can't start now" stays obvious.
- **Danger ("Stop"):** Slate Panel fill, Rose Text bold label, rose outline at 55%; hover fills rose at 16%.
- **Secondary ("Start with browser", "Settings", "Check egress", "Relaunch as Admin"):** Slate Panel fill, Snow label, Slate Edge outline; hover Slate Rule, pressed chip-pressed.
- **Focus:** a 1px focus ring in Dim Slate plus a Slate Edge border.

### Launcher Chips (Launch via CUS dock)
- **Style:** Slate Panel chips with a Slate Rule outline, sized to their content (6px 10px padding). Each leads with an 18px Snow icon, 7px before the label: globe (Browser), half-filled shield (Incognito), `>_` prompt (CUST shell), 8-point sparkle (Claude), hexagon with bolt (Codex), Z stroke (Zed), folded ribbon (VS Code).
- **Icons:** drawn in code as geometry (`ICON_SHAPES` in `guiapp/app.py`), rasterized with 4x4 supersampling, edges blended toward Slate Panel, empty pixels transparent. Monochrome on purpose: icon color never signals state.
- **State:** hover Slate Rule, pressed chip-pressed, disabled Dim Slate text while no proxy is running.

### Cards
- **Corner Style:** square.
- **Background:** Slate Panel with a 1px Slate Rule outline.
- **Content:** bold title, Mist subtitle, then key/value rows (Mist key, mono value). Titles and keys follow the CUS transport, e.g. "CUS (LAN: Ethernet 2)" with an "Adapter" row.
- **Internal Padding:** 12px 14px.

### Status Banner (signature component)
The window's single answer. A full-width strip tinted with the state color at 14% over the canvas, a 1px border of the state color at 60%, a state-colored dot, the 12pt bold headline in Snow, and the ADMIN / NO ADMIN pill on the right. "Relaunch as Admin" appears inside it only when the window is not elevated.

### Status Pills
Mono 9pt labels such as "SOCKS5 :1080  on". On: Signal Emerald text on emerald at 12%. Off: Mist text on Mist at 12%.

### Inputs / Fields
- **Style:** Field Ink well, Snow text, Slate Edge border, 4px padding; the caret is Snow.
- **Focus:** the border switches to Snow.
- **Checkboxes:** Field Ink box; checked fills Signal Emerald.

### Terminal (Log + browser tabs)
Terminal Black pane, 9pt mono Terminal Ink text, 10px 8px padding, a thin Slate Rule scrollbar thumb on a black trough, selection in Slate Rule. Lines are colored per prefix as listed under Colors. The selected notebook tab joins the pane by taking Terminal Black.

## Do's and Don'ts

### Do:
- **Do** take every color from the palette `P` in `guiapp/app.py` by role (`self._paint(widget, fg="muted")`); never hard-code a hex in a widget.
- **Do** keep text at or above 4.5:1 and control borders at or above 3:1; recheck any new tinted background.
- **Do** put state into words as well as color (pills say "on"/"off", the banner says what is wrong).
- **Do** set IPs, ports, SSIDs and adapter names in Cascadia Mono.
- **Do** keep the 12px gutter and check new UI at 680 x 620.

### Don't:
- **Don't** use emerald, amber or rose for anything except network state.
- **Don't** use Signal Rose (#F43F5E) as text; use Rose Text.
- **Don't** add shadows, gradients, glows or rounded-corner images to fake depth.
- **Don't** add a second filled primary button; Snow belongs to "Start serve mode" alone.
- **Don't** add GUI packages beyond the standard library (`tkinter` / `ttk`).
