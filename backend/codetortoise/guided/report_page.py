"""The look and the behaviour of a guided read's report (`report.py`): its style sheet and its script, both put
in the page.

Colors are those of docs/design/guided-read-prototype.html, and in the dark those of the app."""

STYLE = """
:root{color-scheme:light dark;--bg:#faf9f6;--surface:#fff;--ink:#1d1b16;--muted:#655f55;--line:#e3dfd6;--edge:#8d877a;
--accent:#2451b8;--on:#fff;--bad:#b3261e;--warn:#7d5d06;--ok:#2a742d;--add:#e7f5e7;--del:#fbe9e8;--ai:#ddd3fb;
--k1:#ffe08a;--k2:#cfe0ff;--k3:#e6d6ff;--k4:#bfeae5;--mono:ui-monospace,"SF Mono","JetBrains Mono",Menlo,Consolas,monospace}
@media(prefers-color-scheme:dark){:root{--bg:#17161a;--surface:#201f24;--ink:#ece9e2;--muted:#aaa59a;--line:#34323a;
--edge:#7d7988;--accent:#8fb0ff;--on:#17161a;--bad:#f08a82;--warn:#e0b64c;--ok:#7bc47f;--add:#1e3321;--del:#3a2020;--ai:#4f4378;
--k1:#66500f;--k2:#2b4a88;--k3:#573a82;--k4:#1c5a55}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
overflow-wrap:anywhere}
main{max-width:1180px;margin:0 auto;padding:36px 28px 80px}
h1{font-size:32px;line-height:1.22;margin:0 0 12px;max-width:25em;text-wrap:balance}
h2{font-size:24px;line-height:1.3;margin:52px 0 10px;text-wrap:balance}
h3{font-size:18px;line-height:1.4;margin:34px 0 8px}h4{font-size:16px;line-height:1.4;margin:0}
p{margin:0 0 12px;max-width:68ch}ul,ol{margin:0;padding:0;list-style:none}
a{color:var(--accent);text-underline-offset:3px}
code{font:.88em var(--mono)}
:focus-visible{outline:3px solid var(--accent);outline-offset:2px;border-radius:4px}
.muted{color:var(--muted)}.s{font-size:15px;line-height:1.5}
.ai{border-left:2px solid var(--ai);padding-left:14px}
.tap{display:inline-flex;align-items:center;min-height:44px;min-width:44px}
.go{display:flex;align-items:center;min-height:44px;font-weight:650}
.name{color:var(--muted);font-size:15px;margin-bottom:18px}

.batches{border-top:1px solid var(--line)}
.batches>li{display:grid;grid-template-columns:30px minmax(0,1fr) 260px 210px;gap:2px 20px;padding:10px 0 14px;
border-bottom:1px solid var(--line)}
.batches .n{font-weight:700;color:var(--muted);line-height:44px}
.batches .ai{padding-left:12px}
.batches p{margin:0 0 2px}.batches .side{padding-top:10px}.batches .side code{display:block}

.systems{display:flex;flex-wrap:wrap;gap:10px 0;align-items:stretch}
.systems.tall{flex-direction:column;max-width:560px}
.box{flex:1 1 150px;min-width:0;background:var(--surface);border:1px solid var(--line);border-radius:8px;
padding:12px 14px;font-size:15px;
line-height:1.45}
.box.on{border:2px solid var(--accent)}.box strong{display:block;font-size:16px}.box .tap{margin-right:12px}
.pass{flex:0 0 104px;align-self:center;text-align:center;font-size:14px;line-height:1.25;color:var(--muted);
padding:0 6px}
.pass b{display:block;font-size:20px;font-weight:400;color:var(--ink)}
.tall .pass{flex:none;align-self:flex-start;text-align:left;padding:2px 14px}
.tall .box{flex:none;width:100%}
.passes{margin-top:10px}

.chap{margin-top:64px;border-top:3px solid var(--ink);padding-top:26px}.chap>.top h2{margin:0 0 6px}
.facts{color:var(--muted);font-size:15px;line-height:1.5;margin-bottom:6px;max-width:none}
.author{white-space:pre-line;color:var(--muted);font-size:15px;line-height:1.5;margin-bottom:16px}
.exists h3{margin-top:22px}.exists h4{margin-top:16px}.exists p,.creator p{margin:0 0 6px}
.reasons>li{padding:6px 0 8px}.reasons .quote{color:var(--muted);font-size:15px;line-height:1.5;padding-left:16px}
.reasons .quote span{display:block;font-size:14px}
.creator .rows p{margin:4px 0}
.now{font-size:18px;margin:18px 0}
.aside li{font-size:15px;line-height:1.5;color:var(--muted);padding:3px 0;max-width:80ch}
.none{font-size:18px;margin-top:18px}

.pair{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:22px 30px;align-items:start;margin-top:14px}
.pair+.pair{margin-top:34px}
.right{display:grid;gap:22px;min-width:0}
.snip{min-width:0;background:var(--surface);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.snip header{padding:10px 14px;border-bottom:1px solid var(--line)}
.snip header b.f{font:650 16px/1.4 var(--mono)}.snip h4{font:650 16px/1.4 var(--mono)}
.snip header p,.why,.lost{font-size:14px;line-height:1.45;color:var(--muted);margin:0}
.why,.lost{padding:9px 14px}.why{border-bottom:1px solid var(--line)}.lost{border-top:1px solid var(--line)}
.why code,.lost code{color:var(--ink)}
.say{border-top:1px solid var(--line);padding:12px 14px}.say p{margin:0;font-size:16px;line-height:1.5}
.copes{color:var(--ok)}.side_effect{color:var(--bad)}.ignores{color:var(--warn)}.unclear{color:var(--muted)}

.code{overflow-x:auto;font:13.5px/1.65 var(--mono);padding:7px 0;overflow-wrap:normal;tab-size:4}
.code>div,.code>details{min-width:max-content}
.l{white-space:pre;padding-right:14px}
.l i{display:inline-block;width:5.6em;padding-right:.7em;text-align:right;color:var(--muted);font-style:normal;
white-space:pre;
user-select:none;-webkit-user-select:none}
.a{background:var(--add)}.d{background:var(--del)}.o{background:color-mix(in srgb,var(--muted) 12%,transparent)}
.h{font:600 14px/1.5 system-ui,sans-serif;color:var(--muted);padding:12px 14px 4px;position:sticky;left:0;
width:max-content}
mark{color:inherit;border-radius:3px;padding:2px 1px}
.k0{background:color-mix(in srgb,var(--muted) 24%,transparent)}
.k1{background:var(--k1)}.k2{background:var(--k2)}.k3{background:var(--k3)}.k4{background:var(--k4)}
b.k{display:inline-block;min-width:1.55em;padding:0 .3em;margin-right:4px;border-radius:1em;background:var(--ink);
color:var(--surface);
font:700 12px/1.55 system-ui,sans-serif;text-align:center;vertical-align:.08em}

details{border:0}summary{cursor:pointer;min-height:44px;display:flex;align-items:center;gap:9px;font-weight:600;
color:var(--accent)}
summary::-webkit-details-marker{display:none}
summary::before{content:"";flex:none;width:7px;height:7px;margin:0 3px;border:solid currentColor;
border-width:0 2px 2px 0;
transform:rotate(-45deg)}
details[open]>summary::before{transform:rotate(45deg)}
summary h3{margin:0;font-size:17px}summary .s{font-weight:400;color:var(--muted)}
.gap>summary{font:14px/1.4 system-ui,sans-serif;padding-left:14px;position:sticky;left:0;width:max-content}
.fold{border-top:1px solid var(--line);margin-top:14px}.fold+.fold{margin-top:0}
.fold .snip{margin:0 0 14px}
.group>.why{border:0;padding:4px 0 10px;font-size:15px}.group>.why p{margin:0 0 4px}.group{min-width:0}
.group>.snip+.snip{margin-top:14px}.group>.fold{border-bottom:0}.left{display:grid;gap:14px;min-width:0}
.fold .group+.group,#rest .group+.group{margin-top:14px;border-top:1px solid var(--line);padding-top:10px}
noscript p{font-weight:600}
.changes{margin-top:34px;border:1px solid var(--line);border-width:1px 0}.changes .snip{margin:6px 0 18px}
.changes .snip .tap{font-size:15px;margin-right:14px}

.rows>li{padding:10px 0;border-bottom:1px solid var(--line);max-width:80ch}
.rows>li:last-child{border-bottom:0}
.rows p{margin:0}.rows .tag{display:block;font-size:14px;font-weight:650;color:var(--warn)}
.ask{margin-top:30px;border:2px solid var(--ink);border-radius:12px;background:var(--surface);padding:16px 20px}
.ask h3{margin:0 0 6px}.ask li{padding:6px 0;font-weight:600}.ask p{margin:0}.ask .s{font-weight:400;padding:4px 0 0 16px}

.judge{margin-top:34px;border-radius:12px;border:1px solid var(--line);background:var(--surface);
padding:16px 20px 18px;max-width:720px}
.judge h3{margin:0 0 4px}
fieldset{border:0;margin:14px 0 0;padding:0;min-width:0}legend,.judge .note{font-weight:600;padding:0;
margin-bottom:8px;display:block}
.judge .note{margin-top:16px}
.seg{display:flex;gap:8px}.seg label{position:relative;flex:1 1 0;max-width:150px;cursor:pointer}
.seg input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:pointer}
.seg span{display:flex;align-items:center;justify-content:center;min-height:48px;border:1px solid var(--edge);
border-radius:9px;font-weight:600}
.seg input:checked+span{background:var(--accent);border-color:var(--accent);color:var(--on)}
.seg input:checked+span::before{content:"\\2713";margin-right:6px}
.seg input:focus-visible+span{outline:3px solid var(--accent);outline-offset:3px}
textarea{display:block;width:100%;font:16px/1.5 system-ui,sans-serif;color:var(--ink);background:var(--bg);
border:1px solid var(--edge);
border-radius:9px;padding:10px 12px;resize:vertical}
button{font:650 16px system-ui,sans-serif;min-height:48px;padding:10px 22px;border:0;border-radius:9px;
background:var(--accent);
color:var(--on);cursor:pointer}
.next{margin-top:10px}.answers{border-top:3px solid var(--ink);margin-top:64px;padding-top:26px}
.answers h2{margin-top:0}
.answers textarea{margin:14px 0}.answers button{margin:4px 0 12px}
#made{margin-top:40px;border-top:1px solid var(--line)}#made li{padding:4px 0;font-size:15px;line-height:1.5}
[hidden]{display:none}

@media(max-width:860px){
main{padding:22px 16px 56px}h1{font-size:26px}h2{font-size:22px;margin-top:42px}
.batches>li{grid-template-columns:24px minmax(0,1fr);gap:0 8px}.batches .side{grid-column:2;padding:4px 0 0 14px}
.systems{flex-direction:column;gap:0}.box{flex:none;width:100%}
.pass{flex:none;align-self:flex-start;text-align:left;padding:6px 14px}.pass b,.tall .pass b{display:inline-block;
margin-right:9px}
.pass b{transform:rotate(90deg)}
.chap,.answers{margin-top:48px;padding-top:22px}
.pair{grid-template-columns:minmax(0,1fr);gap:14px}
.right{border-left:3px solid var(--line);padding-left:10px;gap:16px}
.code{font-size:13px}.l i{width:4.6em;padding-right:.6em}
.ask,.judge{padding:14px 14px 16px}.seg label{max-width:none}.answers button{width:100%}
}
@media(min-width:861px){.pair>.from-code,.pair>.left{position:sticky;top:16px}.tall .pass b{transform:rotate(90deg);
display:inline-block;margin-right:9px}}
"""

# What is read is taken from the page's own text and put in a text box or on the clipboard, never into markup.
SCRIPT = """
(() => {
  const $ = (id) => document.getElementById(id);
  const judges = [...document.querySelectorAll('.judge')];
  const box = $('copied'), told = $('told');
  const read = (j) => {
    const [good, teaches, clear] = [...j.querySelectorAll('fieldset')].map((f) => f.querySelector(':checked')?.value || '');
    return { good, teaches, clear, note: j.querySelector('textarea').value };
  };
  const stored = (fn) => { try { return fn(window.localStorage); } catch { $('unkept').hidden = false; return null; } };
  const count = () => {
    $('count').textContent = judges.filter((j) => read(j).good).length + ' of ' + judges.length + ' judged';
  };
  judges.forEach((j) => {
    let was = {};
    try { was = JSON.parse(stored((s) => s.getItem(j.dataset.key))) || {}; } catch { /* not ours: start anew */ }
    [was.good, was.teaches, was.clear].forEach((v, k) => j.querySelectorAll('fieldset')[k].querySelectorAll('input')
      .forEach((r) => { if (r.value === v) r.checked = true; }));
    if (typeof was.note === 'string' && was.note) j.querySelector('textarea').value = was.note;
    j.addEventListener('input', () => {
      stored((s) => s.setItem(j.dataset.key, JSON.stringify(read(j))));
      count();
      told.textContent = '';
      if (!box.hidden) box.value = text();
    });
  });
  count();
  const flat = (t) => t.replace(/\\s+/g, ' ').trim();
  const text = () => [
    flat(document.title), flat(document.querySelector('h1').textContent), $('count').textContent, '',
    ...judges.flatMap((j) => {
      const a = read(j);
      const rows = [flat(j.closest('section').querySelector('h2').textContent), '   ' + (a.good || 'Not judged')];
      if (a.teaches) rows.push("   Teaches something the diff doesn't: " + a.teaches.toLowerCase());
      if (a.clear) rows.push('   Clear why this change was made: ' + a.clear.toLowerCase());
      if (a.note.trim()) rows.push('   Note: ' + a.note.trim().split('\\n').join('\\n         '));
      return [...rows, ''];
    })].join('\\n').trimEnd() + '\\n';
  $('copy').addEventListener('click', async () => {
    const all = text();
    try {
      await navigator.clipboard.writeText(all);
      box.hidden = true;
      told.textContent = 'Copied.';
    } catch {
      box.hidden = false;
      box.value = all;
      box.focus();
      box.select();
      told.textContent = 'This browser blocks copying here. The text below is selected: copy it by hand.';
    }
  });
  const scrolls = () => document.querySelectorAll('.code').forEach((c) => {
    if (c.scrollWidth > c.clientWidth) c.tabIndex = 0; else c.removeAttribute('tabindex');
  });
  scrolls();
  addEventListener('resize', scrolls);
  document.addEventListener('toggle', scrolls, true);
  document.querySelectorAll('a[href="#made"]').forEach((a) => a.addEventListener('click', () => { $('made').open = true; }));
})();
"""
