"""How every page looks: fonts, colours, light and dark, and the styles.

The idea: a good grocer at night and a shelf edge. Bottle green carries the frame and the buttons, the page stays a
cool white, and one thing is loud: the mango price label with a punched hole. It marks the price that won and nothing
else, so the eye goes to the answer first. Alexandria (headings, prices, buttons) has Arabic letters of the same
design, because item names come in both; Figtree is for reading.

Contrast is tested (tests/test_design.py): text 4.5:1, controls 3:1, in both modes.
"""
from __future__ import annotations

FONTS = ("<link rel=preconnect href='https://fonts.googleapis.com'><link rel=preconnect href='https://fonts.gstatic.com' crossorigin>"
         "<link rel=stylesheet href='https://fonts.googleapis.com/css2?family=Alexandria:wght@400;500;600;700"
         "&family=Figtree:wght@400;500;600;700&display=swap'>")

LIGHT = {"page": "#F3F7F4", "card": "#FFFFFF", "field": "#F7FAF8", "ink": "#10241B", "muted": "#54685E", "line": "#DBE5DF",
         "edge": "#81958A", "primary": "#0E5E44", "primary-hover": "#0A4632", "on-primary": "#FFFFFF", "soft": "#E2F1E9",
         "label": "#FFC83D", "on-label": "#2A1E00", "danger": "#A81E46", "danger-bg": "#FBE8ED", "focus": "#1B66D1",
         "band": "#0A3A2A", "on-band": "#F2F8F4", "band-muted": "#A9CBBB"}
DARK = {"page": "#0C1713", "card": "#13231C", "field": "#0F1D17", "ink": "#E5EFE9", "muted": "#9FB5AA", "line": "#263A31",
        "edge": "#667F73", "primary": "#74D6AA", "primary-hover": "#97E5C1", "on-primary": "#052619", "soft": "#1A3529",
        "label": "#FFC83D", "on-label": "#2A1E00", "danger": "#FF94AC", "danger-bg": "#3A1823", "focus": "#8DB9FF",
        "band": "#08291E", "on-band": "#F2F8F4", "band-muted": "#A9CBBB"}
THEME = LIGHT["band"]


def _vars(colours: dict[str, str]) -> str:
    return ";".join(f"--{k}:{v}" for k, v in colours.items())


CSS = (":root{color-scheme:light dark;" + _vars(LIGHT) + """;--shadow:0 1px 0 rgba(10,58,42,.04),0 10px 28px -18px rgba(10,58,42,.35);
--ui:'Figtree','Alexandria',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;--head:'Alexandria','Figtree',system-ui,sans-serif}
@media (prefers-color-scheme:dark){:root{""" + _vars(DARK) + """;--shadow:0 1px 0 rgba(0,0,0,.3)}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}[hidden]{display:none!important}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.5 var(--ui)}
a{color:inherit;text-underline-offset:3px;text-decoration-thickness:1px}:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
main{max-width:1120px;margin:0 auto;padding:0 16px 72px}main a{overflow-wrap:anywhere}
h1,h2,h3{font-family:var(--head);text-wrap:balance;margin:0}
h2{display:flex;align-items:center;gap:10px;font-size:20px;line-height:1.3;font-weight:600;margin:40px 0 14px;letter-spacing:-.01em}
h2>.i{width:22px;height:22px;color:var(--primary)}h3{font-size:16px;line-height:1.35;font-weight:600}
@media (min-width:640px){h2{font-size:23px}}
.muted{color:var(--muted)}.small{font-size:13.5px}.warn{color:var(--danger)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.amount,.tag{font-family:var(--head);white-space:nowrap}.num{font:600 17px/1.4 var(--ui);font-variant-numeric:tabular-nums;white-space:nowrap}
code{font-size:.9em;background:var(--soft);padding:1px 6px;border-radius:5px}

/* icons: line drawings, a tile for the kind of item, a round mark per shop */
.i{width:20px;height:20px;flex:none;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
.tile{flex:none;display:grid;place-items:center;width:42px;height:42px;border-radius:12px;background:var(--soft);color:var(--primary)}
.tile .i{width:22px;height:22px}
.mark{flex:none;display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;font:600 10.5px/1 var(--head);letter-spacing:-.02em}
.named{display:inline-flex;align-items:center;gap:8px;min-width:0}

/* the band on top, and the app's tabs */
.top{background:var(--band);color:var(--on-band)}.top .in{max-width:1120px;margin:0 auto;padding:22px 16px 52px}
.top h1{font-size:clamp(1.75rem,4vw,2.5rem);line-height:1.15;font-weight:600;letter-spacing:-.025em;max-width:22ch}
.top p{margin:8px 0 0;color:var(--band-muted);max-width:60ch}.top :focus-visible,.tabs :focus-visible{outline-color:var(--label)}
.where{display:inline-flex;align-items:center;gap:6px;margin:0 0 10px;font-size:14px;color:var(--band-muted)}.where .i{width:16px;height:16px;color:var(--label)}
.steps{display:flex;gap:6px;list-style:none;margin:20px 0 0;padding:0;font-size:13.5px;color:var(--band-muted);max-width:560px}
.steps li{flex:1;padding-top:8px;border-top:3px solid rgba(255,255,255,.18)}.steps .done{border-color:var(--band-muted)}
.steps .on{border-color:var(--label);color:var(--on-band);font-weight:600}
.tabs{display:flex;z-index:6}.tabs a{position:relative;display:flex;align-items:center;font-weight:500;font-size:15px;text-decoration:none}
.brand{display:none}.tabs .badge{position:absolute;min-width:18px;padding:0 5px;border-radius:9px;background:var(--label);color:var(--on-label);font-size:11px;line-height:18px;text-align:center}
@media (min-width:721px){.tabs{position:sticky;top:0;align-items:center;gap:6px;background:var(--band);color:var(--band-muted);
padding:10px max(16px,calc((100vw - 1120px)/2 + 16px));border-bottom:1px solid rgba(255,255,255,.1)}
.brand{display:flex;align-items:center;gap:10px;margin-right:auto;color:var(--on-band);font:600 18px var(--head);letter-spacing:-.02em}
.brand .i{width:24px;height:24px;color:var(--label)}.tabs a{gap:8px;padding:10px 14px;border-radius:12px}.tabs a:hover{color:var(--on-band)}
.tabs a[aria-current]{background:rgba(255,255,255,.12);color:var(--on-band)}.tabs .badge{top:2px;left:26px}
.top .in{padding-top:34px;padding-bottom:64px}[id]{scroll-margin-top:84px}html:not([data-tab=shop])[data-tab] main{padding-top:4px}}
@media (max-width:720px){body{padding-bottom:calc(72px + env(safe-area-inset-bottom))}
.tabs{position:fixed;left:0;right:0;bottom:0;background:var(--card);color:var(--muted);border-top:1px solid var(--line);padding:6px 4px calc(6px + env(safe-area-inset-bottom))}
.tabs a{flex:1;flex-direction:column;gap:2px;font-size:12px}.tabs .i{width:52px;height:30px;padding:4px 15px;border-radius:15px}
.tabs a[aria-current]{color:var(--primary);font-weight:600}.tabs a[aria-current] .i{background:var(--soft)}.tabs .badge{top:-2px;left:calc(50% + 6px)}
body:has(.actionbar) .tabs{display:none}main{padding-bottom:24px}}
html[data-tab]:not([data-tab=shop]) .top,html[data-tab=shop] .tab:not(#tab-shop),html[data-tab=lists] .tab:not(#tab-lists),
html[data-tab=orders] .tab:not(#tab-orders),html[data-tab=prices] .tab:not(#tab-prices),html[data-tab=settings] .tab:not(#tab-settings){display:none}
.tab>h2:first-of-type{margin-top:28px}

/* surfaces: the sheet over the band, then plain panels */
.panel{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:20px}.panel>:last-child{margin-bottom:0}
.panel.plan{position:relative;margin-top:-32px;border-color:transparent;border-radius:24px;box-shadow:var(--shadow)}
@media (prefers-color-scheme:dark){.panel.plan{border-color:var(--line)}}
@media (min-width:640px){.panel.plan{padding:28px}}
.panel+.panel{margin-top:12px}

/* buttons */
button,a.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;font:600 15px/1.25 var(--head);text-decoration:none;border:1.5px solid transparent;
border-radius:14px;min-height:48px;padding:10px 22px;background:var(--primary);color:var(--on-primary);cursor:pointer;transition:background-color .15s,border-color .15s,color .15s}
button:hover,a.btn:hover{background:var(--primary-hover)}button:active,a.btn:active{transform:translateY(1px)}
button[aria-busy]{opacity:.7;cursor:progress}button:disabled{opacity:.45;cursor:default}
button.quiet{background:transparent;color:var(--primary);border-color:var(--edge)}button.quiet:hover{background:var(--soft);border-color:var(--primary)}
button.small,button.yes,button.no{min-height:44px;padding:8px 16px;font-size:14px;border-radius:12px}
button.yes,button.no{background:var(--soft);color:var(--primary)}button.no{background:var(--danger-bg);color:var(--danger)}
button.yes:hover{background:var(--primary);color:var(--on-primary)}button.no:hover{background:var(--danger);color:var(--card)}
button.link{background:none;border:0;color:var(--muted);min-height:44px;padding:4px 2px;font:500 14px var(--ui);text-decoration:underline;text-underline-offset:3px;text-decoration-thickness:1px}
button.link:hover{background:none;color:var(--ink)}button.link .i{width:16px;height:16px}
form.inline{display:inline;margin:0}.actions{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:18px}
.rowactions{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:flex-end}a.back{padding:12px;color:var(--muted)}
@media (max-width:620px){.actions>button:not(.link),.actions>form>button:not(.link),.actions>a.btn{width:100%}.actions>form:has(button:not(.link)){flex:1 1 100%}}

/* fields */
input,select,textarea{font:inherit;color:var(--ink);background:var(--field)}
input[type=text],input:not([type]),input[type=number],select,textarea{min-height:46px;padding:9px 12px;border:1px solid var(--edge);border-radius:12px;max-width:100%}
input[type=number]{width:5em}textarea{width:100%;min-height:180px;padding:14px;border-radius:14px}
input:focus,select:focus,textarea:focus{outline:3px solid var(--focus);outline-offset:0;border-color:transparent;background:var(--card)}
::placeholder{color:var(--muted);opacity:1;font-weight:400}
input[type=checkbox]{width:20px;height:20px;accent-color:var(--primary);vertical-align:-4px}
.itemrow{position:relative;display:grid;grid-template-columns:2fr 1.3fr 1.2fr 1.5fr .8fr 1.25fr;gap:10px;padding:16px 0;border-bottom:1px solid var(--line)}
.itemrow label{display:flex;flex-direction:column;gap:5px;font-size:13px;font-weight:500;color:var(--muted);min-width:0}.itemrow label b{color:var(--danger)}
.itemrow input,.itemrow select{width:100%;min-width:0;font-size:16px;font-weight:400}.itemrow .f-item input,.itemrow .f-line input{font-weight:600}
.sizebox{display:grid;grid-template-columns:1fr 72px;gap:6px}.itemrow .preview,.itemrow .opts{grid-column:1/-1;margin:0}.itemrow .preview{font-size:14.5px;color:var(--muted)}.itemrow .preview:empty{display:none}
.itemrow .preview b{color:var(--ink);font-weight:600}.itemrow .droprow{position:absolute;top:4px;right:-8px;width:44px;min-height:40px;justify-content:center}.itemrow .droprow .i{width:18px;height:18px}
/* one line or separate boxes */
.way{display:inline-flex;padding:4px;gap:4px;margin:0 0 12px;border-radius:16px;background:var(--soft)}
.way button{min-height:44px;padding:8px 18px;border:0;border-radius:12px;background:transparent;color:var(--muted);font:500 15px var(--ui)}
.way button[aria-pressed=true]{background:var(--card);color:var(--ink);font-weight:600;box-shadow:var(--shadow)}
[data-way=line] .for-boxes,[data-way=boxes] .for-line,[data-way=line] .itemrow .f,[data-way=boxes] .itemrow .f-line{display:none}
[data-way=line] .itemrow{grid-template-columns:minmax(0,1fr) 132px 40px;gap:8px 10px;padding:14px 0}[data-way=line] .f-qty>span:first-child{display:none}
[data-way=line] .itemrow .droprow{position:static;grid-row:1;grid-column:3;width:40px;min-height:44px;padding:0}[data-way=line] .f-line{gap:0}
/* what exists for this item */
.opts{display:grid;gap:8px;padding:4px 0 2px}.opts[hidden]{display:none}.optline{display:grid;grid-template-columns:64px minmax(0,1fr);gap:8px;align-items:start}
.optline>span{font-size:13px;font-weight:500;color:var(--muted);line-height:44px}.optline>div{display:flex;flex-wrap:wrap;gap:6px}
.opt{min-height:44px;min-width:44px;padding:6px 14px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink);font:500 14.5px var(--ui)}
.opt:hover{background:var(--soft)}.opt[aria-pressed=true]{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}.opt.more{border-color:transparent;color:var(--primary);font-weight:600}
#addrow{margin-top:16px}
@media (max-width:620px){.itemrow{grid-template-columns:repeat(12,minmax(0,1fr))}.itemrow label{grid-column:span 6}.itemrow .f-item{order:-2;grid-column:span 7}.itemrow .f-qty{order:-1;grid-column:span 5}
[data-way=line] .itemrow{grid-template-columns:minmax(0,1fr) 88px 36px;gap:8px 6px}[data-way=line] .itemrow .f-line{grid-column:1/3;order:0}[data-way=line] .itemrow .droprow{width:36px}
[data-way=line] .itemrow .f-qty{grid-column:2/4;grid-row:2;order:0}[data-way=line] .itemrow .preview{grid-column:1;grid-row:2;align-self:center}
.optline{grid-template-columns:minmax(0,1fr);gap:0}.optline>span{line-height:26px}.optline>div{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;margin:0 -20px;padding:2px 20px}.opt{flex:none}}
.stepper{display:inline-flex;align-items:center;border:1px solid var(--edge);border-radius:14px;background:var(--card);overflow:hidden}
.stepper button{min-height:44px;min-width:42px;padding:0;border:0;border-radius:0;background:transparent;color:var(--primary);font-size:20px}
.stepper button:hover{background:var(--soft)}.stepper :focus-visible{outline-offset:-3px}
.stepper input,.itemrow .stepper input{width:2.6em;min-height:44px;padding:0;border:0;border-radius:0;text-align:center;font:600 16px var(--head);background:transparent}
.itemrow .stepper{display:grid;grid-template-columns:40px minmax(0,1fr) 40px;width:100%}.itemrow .stepper input{width:100%}.itemrow .stepper button{min-width:0}
.stepper+.qty{display:none}.qty{font:600 18px var(--head);color:var(--primary)}
.chips{display:flex;flex-wrap:wrap;gap:8px}.chips.usual{margin:0 0 20px}
.chip{min-height:44px;padding:6px 16px 6px 12px;border:1px solid var(--line);border-radius:22px;background:var(--field);color:var(--ink);font:500 14.5px var(--ui)}
.chip .i{color:var(--primary)}.chip:hover{background:var(--soft)}.chip.on{border-color:var(--primary);background:var(--soft)}
.hint{margin:0 0 10px;font-size:14px;color:var(--muted)}
fieldset{border:1px solid var(--line);border-radius:14px;padding:10px 14px;margin:0 0 12px;min-width:0}legend{font-weight:600;font-size:14px;padding:0 6px}
label.check{display:flex;gap:10px;align-items:center;min-height:40px;font-size:15px}fieldset.brands{display:flex;flex-wrap:wrap;gap:4px 18px}
.savelist{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin-top:20px;padding-top:18px;border-top:1px solid var(--line)}
.savelist label{display:flex;flex-direction:column;gap:5px;font-size:13.5px;color:var(--muted);flex:1 1 200px}

/* what folds */
summary{cursor:pointer}details.choose,details.more,details.adjust,details.rule,details.filters,details.feerow{interpolate-size:allow-keywords}
details.choose{margin:4px 0 0}#addrow+details.choose{margin-top:14px}details.choose>summary,details.more>summary,details.notes>summary{min-height:44px;display:flex;align-items:center;gap:8px;font-weight:500;font-size:15px;color:var(--muted);list-style:none}
summary::-webkit-details-marker{display:none}
details.choose>summary::before,details.more>summary::before,details.notes>summary::before,details.filters>summary::after,details.feerow>summary::after{content:"";flex:none;width:9px;height:9px;margin:0 4px;
border:solid currentColor;border-width:0 1.75px 1.75px 0;transform:rotate(-45deg);transition:transform .15s}
details.filters>summary::after,details.feerow>summary::after{margin-left:auto}
details.choose[open]>summary::before,details.more[open]>summary::before,details.notes[open]>summary::before,details.filters[open]>summary::after,details.feerow[open]>summary::after{transform:rotate(45deg)}
details.choose.pick>summary{font:600 16px var(--head);color:var(--ink)}details.more>summary{color:var(--primary);font-weight:600}
.rules{font-size:14.5px;line-height:1.6;max-width:76ch}.rules ol{padding-left:20px}.rules li{margin:4px 0}
ul.list{list-style:none;margin:0;padding:0}ul.list>li{display:flex;justify-content:space-between;align-items:center;gap:14px;padding:14px 0;border-bottom:1px solid var(--line)}
ul.list>li:first-child{padding-top:0}ul.list>li:last-child{border-bottom:0}ul.list>li>:first-child{min-width:0;overflow-wrap:anywhere}

.past .what{flex:1}.past .what a{display:block;font-weight:600;text-decoration:none}.past .what a:hover{text-decoration:underline}
@media (max-width:620px){.past>li{flex-wrap:wrap;gap:4px 14px!important}.past .what{flex:1 1 100%}.past .num{flex:1}}

/* the household list */
.basket>li{display:grid!important;grid-template-columns:auto minmax(0,1fr) auto auto;gap:4px 14px!important}
.basket .what{min-width:0}.basket .what b{font:600 16px/1.35 var(--head)}.basket .below{grid-column:2/-1}
@media (max-width:620px){.basket>li{grid-template-columns:auto minmax(0,1fr) auto}.basket .what{grid-column:2/-1}.basket form.stepper{grid-column:2;justify-self:start}.basket .drop{grid-column:3}}
.fields{display:flex;flex-wrap:wrap;gap:4px 14px;margin:2px 0 0;font-size:14px}.fields i{font-style:normal;color:var(--muted);margin-right:3px}.fields .open,.basket .fields span:first-child{display:none}

/* a replacement rule: one quiet line that opens to the choices */
details.rule>summary{display:inline-flex;align-items:center;gap:8px;min-height:44px;font-size:14.5px;color:var(--muted);list-style:none}
details.rule>summary .i{width:17px;height:17px;color:var(--primary)}details.rule>summary b{color:var(--ink);font-weight:600;text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px}
.rulebook{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:8px;margin:4px 0 12px}
.rulebook button{justify-content:flex-start;gap:12px;text-align:left;padding:12px 14px;background:var(--card);color:var(--ink);border:1px solid var(--line)}
.rulebook button:hover{background:var(--soft)}.rulebook .i{color:var(--primary);width:22px;height:22px}.rulebook small{display:block;font:400 13.5px/1.35 var(--ui);color:var(--muted);margin-top:2px}
.rulebook button[aria-pressed=true]{border-color:var(--primary);background:var(--soft);box-shadow:inset 0 0 0 1px var(--primary)}

/* the price label: only for the price that won */
.tag{display:inline-flex;align-items:baseline;gap:5px;font-weight:600;line-height:1.1;font-size:20px}.tag small{font-size:.55em;font-weight:500}
.tag.big,.best .amount{background:radial-gradient(circle at 13px 50%,transparent 4px,var(--label) 4.6px);color:var(--on-label);border-radius:8px 12px 12px 8px}
.tag.big{font-size:clamp(30px,8vw,42px);font-weight:700;padding:11px 18px 11px 28px;letter-spacing:-.03em}
.plan .head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px 24px}.plan .head h2{margin:0;font-size:26px}
.plan .head p{margin:2px 0 0}
.split{display:flex;gap:3px;height:12px;margin:22px 0 10px;border-radius:6px;overflow:hidden}.split i{min-width:6px}
.legend{display:flex;flex-wrap:wrap;gap:8px 20px;list-style:none;margin:0;padding:0;font-size:14.5px}.legend b{font-family:var(--head);font-weight:600}
.saving,.notice:has(>.i){display:flex;gap:12px;align-items:flex-start}.saving,.notice{margin:18px 0 0;padding:13px 16px;border-radius:14px;background:var(--soft)}
.saving .i,.notice>.i{color:var(--primary);margin-top:2px}.notice{background:var(--danger-bg)}.notice>.i,.notice b{color:var(--danger)}.notice .link{color:var(--ink);min-height:0;display:inline}.notice.small{font-size:14.5px}
.notice+.notice{margin-top:12px}.skipped p{margin:0 0 8px}.skipped .choose{margin:0 0 6px}.notice.undo{background:var(--soft)}.notice.undo>.i{color:var(--primary)}.notice.undo b{color:var(--ink)}
.progress{margin:22px 0 0}

/* orders */
.orders{display:grid;gap:14px;margin-top:18px}@media (min-width:900px){.orders{grid-template-columns:repeat(auto-fit,minmax(360px,1fr))}}
.order{border:1px solid var(--line);border-radius:18px;padding:18px;background:var(--card)}
.order>header{display:flex;align-items:center;gap:12px}@media (max-width:620px){.order{padding:16px 14px}.order>header .mark{width:36px!important;height:36px!important;font-size:13px!important}}.order>header .mark{width:42px;height:42px;font-size:15px}.order>header>div{flex:1;min-width:0}
.order>header>div:last-child{flex:none;text-align:right}.order>header .num{font:600 19px/1.3 var(--head)}.order ul{list-style:none;margin:14px 0 0;padding:0}
.order li{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-top:1px solid var(--line);font-size:15px}
.order li>span:last-child{font:600 16px var(--ui);font-variant-numeric:tabular-nums;white-space:nowrap}.order .sum{display:block;margin:0;padding:0}
.order.done{border-color:var(--primary);background:var(--soft)}.order.done .tile{background:var(--card)}.order .ok{display:flex;justify-content:flex-end}.ok,.okay{display:inline-flex;align-items:center;gap:5px;font-size:14px;font-weight:600;color:var(--primary)}
.ok .i,.okay .i{width:16px;height:16px}
.withimg{display:flex;gap:12px;align-items:center;min-width:0}.withimg>span:last-child{min-width:0;overflow-wrap:anywhere}
img.mini{width:42px;height:42px;object-fit:contain;background:#fff;border:1px solid var(--line);border-radius:12px;padding:3px;flex:none}
.swap{display:inline-flex;align-items:center;gap:5px;font-size:13.5px;font-weight:600;color:var(--danger)}.swap .i{width:15px;height:15px}
.good,.high{display:flex;align-items:center;gap:5px;font-size:13.5px;font-weight:500}.good{color:var(--primary)}.high{color:var(--muted)}.good .i,.high .i{width:15px;height:15px}
.paid{display:flex;gap:10px;align-items:flex-end;margin-top:14px;padding-top:14px;border-top:1px solid var(--line)}.paid label{flex:1}
.feegrid label,.paid label{display:flex;flex-direction:column;gap:5px;font-size:13.5px;color:var(--muted);min-width:0}.feegrid input,.paid input[name=paid]{width:100%}

/* how many shops */
.segment{position:relative;z-index:1;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;margin:-32px 0 44px;padding:5px;border-radius:20px;background:var(--card);box-shadow:var(--shadow);border:1px solid var(--line)}
.segment button{width:100%;height:100%;flex-direction:column;gap:2px;padding:10px 6px;border-radius:15px;background:transparent;color:var(--ink)}
.segment small{font:500 13px var(--ui);color:var(--muted)}.segment button:hover{background:var(--soft)}.segment button.on{background:var(--primary);color:var(--on-primary)}.segment button.on small{color:inherit}
.segment~.panel.plan{margin-top:0}
details.filters{margin:-28px 0 16px;padding:6px 18px}details.filters>summary{display:flex;align-items:center;gap:10px;min-height:44px;list-style:none}details.filters>summary .i{color:var(--primary)}
details.filters form{padding:12px 0 14px}.fgrid{display:grid;gap:0 12px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr))}

@media (max-width:620px){.segment button{font-size:13.5px;white-space:nowrap}}

/* item by item */
.line{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px;margin:14px 0}
.line>header{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}.line>header h3{flex:1 1 180px;font-size:17px;min-width:0;overflow-wrap:anywhere}
.ask{display:inline-flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:14.5px}.state{font-size:14px}.state.pick{color:var(--danger);font-weight:600}
.conf{font-size:13px;color:var(--muted)}.conf.low{color:var(--danger)}
.under{display:flex;flex-wrap:wrap;align-items:flex-start;gap:0 24px;margin:4px 0 12px}.under details[open]{flex:1 1 100%}
details.adjust>summary{list-style:none;display:flex;flex-wrap:wrap;align-items:center;gap:4px 14px;min-height:44px}
details.adjust .edit{display:inline-flex;align-items:center;gap:6px;font-size:14.5px;font-weight:600;color:var(--primary)}details.adjust .edit .i{width:16px;height:16px}
details.adjust .fields span:first-child{display:none}.adjust .droprow{display:none}.adjust .itemrow{border:0;padding:6px 0}
.labels{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.label{display:flex;flex-direction:column;align-items:flex-start;gap:3px;border:1px solid var(--line);border-radius:14px;padding:12px;min-width:0}
.label.best{border-color:var(--primary);box-shadow:inset 0 0 0 1px var(--primary)}.label.close{border-style:dashed;border-color:var(--edge)}
.label .shop{display:flex;align-items:center;gap:7px;font-size:13.5px;font-weight:600;min-height:32px;line-height:1.2}.label .mark{width:22px;height:22px;font-size:9px}
.label .amount{font-size:22px;font-weight:600;line-height:1.2;letter-spacing:-.02em}.best .amount{padding:4px 10px 4px 23px;font-weight:700}
.label .product{font-size:14px;line-height:1.35;text-decoration:none}.label .product:hover{text-decoration:underline}.label form{margin-top:auto}
.flag{font-size:13px;color:var(--muted)}.flag.close{color:var(--danger)}.flag:empty{display:none}.missing{font-size:14px;margin:12px 0 0}
img.thumb,.thumb.nophoto{display:grid;place-items:center;width:100%;height:92px;object-fit:contain;background:#fff;border-radius:10px;color:var(--primary)}
.thumb.nophoto{background:var(--soft)}.thumb.nophoto .i{width:34px;height:34px;stroke-width:1.4}
.choices{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(236px,1fr);gap:10px;overflow-x:auto;padding:10px 0 8px;scroll-snap-type:x proximity}
.choice{scroll-snap-align:start;display:flex;flex-direction:column;gap:6px;border:1px solid var(--line);border-radius:14px;padding:14px}
.choice h3{font-size:15px}.choice h3 a{text-decoration:none}.choice p{margin:0}.choice .push{margin-top:auto;padding-top:8px}.choice .push button{width:100%}
ul.sold{list-style:none;margin:0;padding:0;font-size:14px}.sold li{display:flex;justify-content:space-between;gap:8px;padding:6px 0;border-top:1px solid var(--line)}.sold .num{font-size:14px}
.choice[hidden],.anyfit[hidden],.optline[hidden],.opt[hidden],.remembered>li[hidden]{display:none}
.why{display:flex;gap:10px;margin:6px 0 10px}.why .i{color:var(--primary);flex:none;margin-top:3px}.narrow{display:grid;gap:8px;margin:0 0 12px}.opt small{font-weight:400;opacity:.8;font-size:12.5px}
.lowest{display:inline-block;padding:2px 8px;border-radius:8px;background:var(--soft);color:var(--primary);font-size:12.5px;font-weight:600}
.count:empty{display:none}.count{margin:2px 0 0}.second{display:flex;gap:10px;align-items:center;margin:12px 0 0}.second .i{color:var(--primary);flex:none}.doubt{margin-top:12px}
.remembered{list-style:none;margin:0;padding:0}.remembered>li{display:grid;grid-template-columns:64px minmax(0,1fr) auto;gap:14px;padding:16px 0;border-top:1px solid var(--line);align-items:start}
.remembered>li:first-child{border-top:0}.remembered h3{margin:0 0 2px;font-size:16px}.remembered p{margin:2px 0}.remembered .thumb{width:64px;height:64px;margin:0}.remembered p .i{width:16px;height:16px;vertical-align:-3px;color:var(--primary)}
.find{display:grid;gap:5px;font-size:14px;font-weight:500;color:var(--muted);margin:0 0 8px;max-width:420px}.chips form{display:inline-flex}.clear p{margin:4px 0 12px}.clear form{display:block;margin:0 0 14px}
@media (max-width:620px){.remembered>li{grid-template-columns:48px minmax(0,1fr)}.remembered .thumb{width:48px;height:48px}.remembered .do{grid-column:2}}
.sold a{color:var(--primary);font-weight:600}.anyfit{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;margin:4px 0 0}

/* tables */
.lead{margin:0 0 14px}.tablewrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:15px}
th,td{text-align:left;padding:12px 8px;border-top:1px solid var(--line);vertical-align:middle}thead th{border-top:0;color:var(--muted);font-weight:500;font-size:13.5px}
tbody th{font-weight:600}table .num{text-align:right;font-size:15px}th.num{font-family:var(--ui);font-weight:500}
table.oneshop tbody th .link{display:block}table.oneshop details summary{color:var(--danger);font-size:14px;min-height:32px}table.oneshop ul{margin:4px 0;padding-left:18px;font-size:14px}
@media (min-width:621px){table.oneshop thead th:is(:nth-child(2),:nth-child(4),:nth-child(5)){text-align:right}table.oneshop{table-layout:fixed}table.oneshop th:first-child{width:30%}}
@media (max-width:620px){.plain .wide{display:none}table.oneshop thead{display:none}table.oneshop tr{display:grid;grid-template-columns:1fr auto;gap:2px 10px;padding:12px 0;border-top:1px solid var(--line)}
table.oneshop th,table.oneshop td{border:0;padding:0}table.oneshop td:nth-child(4),table.oneshop td:nth-child(5){display:none}table.oneshop td:last-child{grid-column:1/-1}}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(136px,1fr));gap:18px 16px;margin-bottom:18px}.stat{display:flex;gap:12px;align-items:center}
.stat b{display:block;font:600 22px/1.2 var(--head);letter-spacing:-.02em}.stat div span{font-size:14px;color:var(--muted)}

/* settings: icon, what it is, its one button */
.rows{list-style:none;margin:0;padding:0}.rows>li{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:4px 16px;align-items:center;padding:16px 0;border-top:1px solid var(--line)}
.rows>li:first-child{padding-top:0;border-top:0}.rows>li:last-child{padding-bottom:0}.rows b{font:600 16px var(--head)}.rows p{margin:2px 0 0;font-size:14.5px;color:var(--muted);max-width:62ch}
@media (max-width:620px){.rows>li{grid-template-columns:auto minmax(0,1fr)}.rows .do{grid-column:2;margin-top:8px}}
.rows .on{color:var(--primary);font:600 14px var(--ui)}
.restock>li{display:grid!important;grid-template-columns:auto auto minmax(0,1fr) auto;gap:4px 14px!important}.restock input[type=checkbox]{width:24px;height:24px;margin:10px 0}
.restock .what b{font:600 16px/1.35 var(--head)}.restock .what p{margin:2px 0 0;font-size:14.5px;color:var(--muted)}.restock .on{color:var(--primary);font:600 14px var(--ui);white-space:nowrap}
.restock .below{grid-column:3/-1}.restock .rowactions{justify-content:flex-start}.howmany{display:flex;align-items:center;gap:8px}.howmany input{width:4.6em;text-align:center}
.lasts{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:10px 0 4px}.lasts label{display:flex;align-items:center;gap:8px}.lasts input{width:5.4em}
.addhabit,.weekly{display:flex;flex-wrap:wrap;align-items:end;gap:12px}.addhabit{margin-top:18px;padding-top:16px;border-top:1px solid var(--line)}.addhabit label,.weekly label{display:grid;gap:6px;font-size:15px}.addhabit .grow{flex:1 1 260px}.addhabit .grow input{width:100%}.addhabit input[type=number]{width:8.5em}.weekly p{flex-basis:100%;margin:0}
@media (max-width:620px){.restock>li{grid-template-columns:auto minmax(0,1fr) auto}.restock .tile{display:none}.restock .below{grid-column:1/-1}.howmany span{display:none}}
.feerow{border-top:1px solid var(--line)}div.feerow{padding:14px 0}.feerow>summary{display:flex;align-items:center;gap:12px;min-height:56px;padding:6px 0;list-style:none}
.feerow .who{min-width:0}.feerow .small{font-size:13.5px}.feegrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;padding:4px 0 16px}@media (max-width:620px){.feegrid{grid-template-columns:1fr 1fr}}
.setup{list-style:none;margin:0;padding:0}.setup li{display:flex;gap:16px;padding:16px 0;border-top:1px solid var(--line)}.setup li:first-child{border:0;padding-top:0}
.setup li>div{min-width:0;overflow-wrap:anywhere}.stepno{flex:none;display:grid;place-items:center;width:34px;height:34px;border-radius:50%;border:1.5px solid var(--edge);font:600 14px var(--head)}
.stepno[data-ok]{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}.qr{margin:14px 0}.qr svg{max-width:100%;height:auto;border-radius:14px}
progress{display:block;width:100%;height:10px;margin:14px 0;border:0;border-radius:5px;overflow:hidden;background:var(--soft);accent-color:var(--primary)}
progress::-webkit-progress-bar{background:var(--soft)}progress::-webkit-progress-value{background:var(--primary);border-radius:5px;transition:width .3s}progress::-moz-progress-bar{background:var(--primary)}
.empty{display:flex;gap:16px;align-items:center}.empty p{margin:0;color:var(--muted)}
.notes{margin-top:28px;font-size:14.5px}.notes p{margin:6px 0}
.actionbar{display:none}
@media (max-width:720px){.actionbar{display:flex;gap:10px;position:fixed;left:0;right:0;bottom:0;padding:10px 16px calc(10px + env(safe-area-inset-bottom));background:var(--card);border-top:1px solid var(--line);z-index:5}
.actionbar a{flex:1;display:flex;align-items:center;justify-content:center;gap:8px;min-height:50px;border-radius:14px;border:1.5px solid var(--edge);color:var(--primary);font:600 15px var(--head);text-decoration:none}
.actionbar a.go{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
""")
