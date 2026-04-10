from __future__ import annotations

from spinup_server.config import SpinupConfig, KEYS_PATH
from spinup_server.services import porkbun, cloudflare


# ── Analytics infrastructure constants ───────────────────────

D1_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id          INTEGER  PRIMARY KEY AUTOINCREMENT,
  project     TEXT     NOT NULL,
  event       TEXT     NOT NULL,
  data        TEXT     DEFAULT '{}',
  url         TEXT,
  referrer    TEXT,
  ua          TEXT,
  ts          INTEGER,
  created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS leads (
  id          INTEGER  PRIMARY KEY AUTOINCREMENT,
  project     TEXT     NOT NULL,
  email       TEXT     NOT NULL,
  source      TEXT,
  message     TEXT,
  ts          INTEGER,
  created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_events_project_ts  ON events(project, ts);
CREATE INDEX IF NOT EXISTS idx_events_event        ON events(event);
CREATE INDEX IF NOT EXISTS idx_leads_project       ON leads(project);
"""

# Tracking worker — receives POST payloads from frontend tracking.ts,
# filters bots, writes to D1, and serves an analytics dashboard at GET /dashboard.
# The database binding name is "DB". DASHBOARD_KEY is injected via wrangler.toml [vars].
TRACKING_WORKER_JS = r"""
export default {
  async fetch(request, env) {
    const reqUrl = new URL(request.url);
    const cors = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
    };

    // ── Dashboard ──────────────────────────────────────────────
    if (request.method === 'GET' && reqUrl.pathname === '/dashboard') {
      const key = reqUrl.searchParams.get('key') || '';
      if (!env.DASHBOARD_KEY || key !== env.DASHBOARD_KEY) {
        return new Response('Unauthorized', { status: 401, headers: { 'Content-Type': 'text/plain' } });
      }
      return await serveDashboard(env.DB, reqUrl.searchParams);
    }

    // ── Tracking ───────────────────────────────────────────────
    if (request.method === 'OPTIONS') return new Response(null, { headers: cors });
    if (request.method !== 'POST')   return new Response('Method not allowed', { status: 405, headers: cors });

    const ua = request.headers.get('User-Agent') || '';
    if (isBot(ua)) return new Response('ok', { headers: cors });

    let body;
    try { body = await request.json(); } catch { return new Response('Bad JSON', { status: 400, headers: cors }); }

    const { project, event, data, url: pageUrl, referrer, ua: bodyUa, ts } = body;
    if (!project || !event) return new Response('Bad request', { status: 400, headers: cors });

    const now = ts || Date.now();

    try {
      await env.DB.prepare(
        'INSERT INTO events (project, event, data, url, referrer, ua, ts) VALUES (?, ?, ?, ?, ?, ?, ?)'
      ).bind(
        project, event,
        JSON.stringify(data || {}),
        (pageUrl  || '').slice(0, 500),
        (referrer || '').slice(0, 500),
        (bodyUa || ua).slice(0, 300),
        now
      ).run();

      if (event === 'signup' && data?.email) {
        await env.DB.prepare(
          'INSERT OR IGNORE INTO leads (project, email, source, ts) VALUES (?, ?, ?, ?)'
        ).bind(project, data.email, 'signup', now).run();
      }
      if (event === 'feedback' && (data?.email || data?.message)) {
        await env.DB.prepare(
          'INSERT INTO leads (project, email, source, message, ts) VALUES (?, ?, ?, ?, ?)'
        ).bind(project, data?.email || '', 'feedback', (data?.message || '').slice(0, 1000), now).run();
      }
      if (event === 'premium_click' && data?.step === 'checkout' && body.email) {
        await env.DB.prepare(
          'INSERT OR IGNORE INTO leads (project, email, source, ts) VALUES (?, ?, ?, ?)'
        ).bind(project, body.email, 'premium', now).run();
      }
    } catch (e) {
      return new Response('DB error', { status: 500, headers: cors });
    }

    return new Response('ok', { headers: cors });
  }
};

// ── Dashboard ──────────────────────────────────────────────────────────────────

const CSS = `
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f8fafc;color:#0f172a;min-height:100vh;font-size:14px;line-height:1.5}
a{color:inherit;text-decoration:none}
/* Header */
.hdr{background:#fff;border-bottom:1px solid #e2e8f0;padding:0 32px;display:flex;align-items:stretch;height:54px;gap:0}
.logo{font-size:15px;font-weight:700;color:#0f172a;display:flex;align-items:center;margin-right:28px;letter-spacing:-.02em}
.logo b{color:#15803d}
.nav{display:flex;align-items:stretch;gap:0}
.nav-a{display:flex;align-items:center;padding:0 15px;font-size:13px;font-weight:500;color:#64748b;border-bottom:2px solid transparent;white-space:nowrap}
.nav-a:hover{color:#0f172a}
.nav-a.on{color:#15803d;border-bottom-color:#15803d}
.period-group{display:flex;align-items:center;gap:3px;margin-left:auto;flex-wrap:wrap}
.pbtn{padding:4px 10px;border-radius:5px;font-size:12px;font-weight:500;color:#64748b;white-space:nowrap}
.pbtn:hover{background:#f1f5f9;color:#0f172a}
.pbtn.on{background:#f0fdf4;color:#15803d}
.psep{color:#d1d5db;font-size:13px;margin:0 2px;user-select:none}
.dp{font-size:12px;padding:3px 7px;border:1px solid #e2e8f0;border-radius:5px;color:#0f172a;font-family:inherit;cursor:pointer;background:#fff}
.dp:focus{outline:none;border-color:#15803d}
/* Sub-nav for project pills */
.subnav{background:#fff;border-bottom:1px solid #e2e8f0;padding:0 32px;display:flex;align-items:center;gap:8px;height:44px;overflow-x:auto}
.pill{padding:4px 13px;border-radius:20px;font-size:13px;font-weight:500;color:#64748b;border:1px solid #e2e8f0;white-space:nowrap}
.pill:hover{border-color:#bbf7d0;color:#15803d}
.pill.on{background:#15803d;border-color:#15803d;color:#fff}
/* Content */
.main{padding:28px 32px;max-width:1140px}
.sec{margin-bottom:28px}
.sec-title{font-size:11px;font-weight:600;color:#94a3b8;text-transform:uppercase;letter-spacing:.07em;margin-bottom:12px}
/* Cards */
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(155px,1fr));gap:14px;margin-bottom:28px}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:18px 20px;box-shadow:0 1px 2px rgba(0,0,0,.04)}
.card .val{font-size:28px;font-weight:700;letter-spacing:-.03em;line-height:1;color:#0f172a}
.card .lbl{font-size:11px;font-weight:600;color:#94a3b8;margin-top:5px;text-transform:uppercase;letter-spacing:.05em}
/* Table */
.tbl-wrap{background:#fff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.04)}
table{width:100%;border-collapse:collapse}
thead th{padding:10px 16px;text-align:left;font-size:11px;font-weight:600;color:#94a3b8;text-transform:uppercase;letter-spacing:.06em;background:#f8fafc;border-bottom:1px solid #e2e8f0}
tbody td{padding:10px 16px;font-size:13px;color:#0f172a;border-bottom:1px solid #f1f5f9}
tbody tr:last-child td{border-bottom:none}
tbody tr:hover td{background:#f8fafc}
.num{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;color:#15803d}
.muted{color:#94a3b8;font-size:12px}
.tag{display:inline-block;padding:1px 7px;border-radius:4px;font-size:11px;font-weight:600;background:#f0fdf4;color:#15803d}
.tag.s{background:#f0fdf4;color:#15803d}
.tag.f{background:#fdf4ff;color:#9333ea}
.tag.p{background:#fff7ed;color:#ea580c}
/* Funnel */
.funnel{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:20px 24px;box-shadow:0 1px 2px rgba(0,0,0,.04)}
.fr{display:flex;align-items:center;gap:14px;padding:9px 0;border-bottom:1px solid #f1f5f9}
.fr:last-child{border-bottom:none}
.fl{width:88px;font-size:13px;color:#64748b;font-weight:500;text-transform:capitalize}
.fc{width:46px;font-size:20px;font-weight:700;color:#0f172a;text-align:right}
.ft{flex:1;background:#f1f5f9;border-radius:3px;height:5px;overflow:hidden}
.fb{height:5px;border-radius:3px;background:#15803d}
.fp{width:44px;font-size:12px;color:#94a3b8;text-align:right}
.empty{color:#cbd5e1;padding:20px 0;font-size:13px}
.msg{max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#64748b}
/* Responsive */
@media(max-width:640px){
  .hdr{padding:0 14px;flex-wrap:wrap;height:auto;min-height:54px;gap:0}
  .logo{margin-right:auto;padding:12px 0}
  .nav{order:3;width:100%;border-top:1px solid #e2e8f0;overflow-x:auto}
  .nav-a{padding:0 12px;height:38px}
  .period-group{order:2;margin-left:0;padding:8px 0}
  .pbtn{padding:4px 8px}
  .subnav{padding:0 14px}
  .main{padding:16px 14px}
  .cards{grid-template-columns:repeat(2,1fr);gap:10px}
  .card{padding:14px 16px}
  .card .val{font-size:22px}
  .tbl-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
  thead th,tbody td{padding:8px 12px;white-space:nowrap}
  .msg{max-width:140px}
  .fl{width:70px;font-size:12px}
  /* Project comparison: card rows instead of wide table */
  .resp-tbl thead{display:none}
  .tbl-wrap:has(.resp-tbl){background:transparent;border:none;box-shadow:none;overflow:visible}
  .resp-tbl tbody tr{display:block;background:#fff;border:1px solid #e2e8f0;border-radius:10px;margin-bottom:10px;padding:4px 0;box-shadow:0 1px 2px rgba(0,0,0,.04)}
  .resp-tbl tbody td{display:flex;justify-content:space-between;align-items:center;padding:8px 16px;border-bottom:1px solid #f1f5f9;text-align:right;white-space:normal}
  .resp-tbl tbody tr:last-child td{border-bottom:none}
  .resp-tbl tbody td:last-child{border-bottom:none}
  .resp-tbl tbody td::before{content:attr(data-label);color:#94a3b8;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;text-align:left;flex-shrink:0;margin-right:12px}
  .resp-tbl tbody td.num{color:#0f172a;font-weight:600}
}
`;

async function serveDashboard(db, params) {
  const key  = params.get('key') || '';
  const view = params.get('view') === 'project' ? 'project' : 'overview';

  // ── Time range ────────────────────────────────────────────────
  const nowMs    = Date.now();
  const todayStr = new Date(nowMs).toISOString().slice(0, 10);
  const fromParam = params.get('from');
  const toParam   = params.get('to');
  let fromMs, toMs, period, fromStr, toStr;

  if (fromParam && toParam) {
    fromMs  = new Date(fromParam + 'T00:00:00Z').getTime();
    toMs    = new Date(toParam   + 'T23:59:59Z').getTime();
    period  = 'custom';
    fromStr = fromParam;
    toStr   = toParam;
  } else {
    period  = ['1d','7d','30d','90d','all'].includes(params.get('period')) ? params.get('period') : '7d';
    const days = { '1d':1, '7d':7, '30d':30, '90d':90, 'all':0 }[period] ?? 7;
    fromMs  = days > 0 ? nowMs - days * 86400000 : 0;
    toMs    = nowMs;
    fromStr = new Date(fromMs).toISOString().slice(0, 10);
    toStr   = todayStr;
  }

  const rangeLabel = period === 'custom' ? `${fromStr} → ${toStr}`
    : period === 'all' ? 'all time' : `last ${period}`;

  // ── URL builders ──────────────────────────────────────────────
  const base      = `?key=${encodeURIComponent(key)}`;
  const rangeQs   = period === 'custom' ? `&from=${fromStr}&to=${toStr}` : `&period=${period}`;
  const periodQs  = (p, extra='') => `${base}&view=${view}${extra}&period=${p}`;
  const viewQs    = (v, extra='') => `${base}&view=${v}${extra}${rangeQs}`;
  const projExtra = view==='project' && params.get('project') ? '&project='+encodeURIComponent(params.get('project')) : '';

  // ── Queries ────────────────────────────────────────────────────
  const { results: summary } = await db.prepare(
    `SELECT project,
       SUM(CASE WHEN event='page_view' THEN 1 ELSE 0 END) as views,
       SUM(CASE WHEN event='cta_click' THEN 1 ELSE 0 END) as cta,
       SUM(CASE WHEN event='signup' THEN 1 ELSE 0 END) as signups,
       SUM(CASE WHEN event='feedback' THEN 1 ELSE 0 END) as feedback,
       SUM(CASE WHEN event='premium_click' AND json_extract(data,'$.step')='checkout' THEN 1 ELSE 0 END) as checkouts,
       COUNT(*) as total
     FROM events WHERE ts>=? AND ts<=? GROUP BY project ORDER BY views DESC`
  ).bind(fromMs, toMs).all();

  const { results: leadCounts } = await db.prepare(
    'SELECT project, COUNT(*) as cnt FROM leads GROUP BY project'
  ).all();
  const leadMap = Object.fromEntries(leadCounts.map(r => [r.project, r.cnt]));

  const projects     = summary.map(r => r.project);
  const firstProject = projects[0] || '';
  const overviewUrl  = viewQs('overview');
  const projectUrl   = viewQs('project', firstProject ? `&project=${encodeURIComponent(firstProject)}` : '');

  // ── Header ─────────────────────────────────────────────────────
  const quickBtns = ['1d','7d','30d','90d','all'].map(p =>
    `<a href="${periodQs(p, projExtra)}" class="pbtn${p===period?' on':''}">${p==='all'?'All time':p}</a>`
  ).join('');

  const header = `
<div class="hdr">
  <div class="logo">Spinup <b>Analytics</b></div>
  <nav class="nav">
    <a href="${overviewUrl}" class="nav-a${view==='overview'?' on':''}">Overview</a>
    <a href="${projectUrl}"  class="nav-a${view==='project'?' on':''}">Projects</a>
  </nav>
  <div class="period-group">
    ${quickBtns}
    <span class="psep">|</span>
    <input type="date" id="dp-from" class="dp" value="${fromStr}" max="${todayStr}">
    <span class="psep">→</span>
    <input type="date" id="dp-to"   class="dp" value="${toStr}"   max="${todayStr}">
  </div>
</div>`;

  // ── Overview ───────────────────────────────────────────────────
  if (view === 'overview') {
    const totViews     = summary.reduce((s,r)=>s+r.views,0);
    const totSignups   = summary.reduce((s,r)=>s+r.signups,0);
    const totCheckouts = summary.reduce((s,r)=>s+r.checkouts,0);
    const totLeads     = leadCounts.reduce((s,r)=>s+r.cnt,0);

    const content = `
<div class="main">
  <div class="cards">
    <div class="card"><div class="val">${totViews}</div><div class="lbl">Total Views</div></div>
    <div class="card"><div class="val">${totSignups}</div><div class="lbl">Email Signups</div></div>
    <div class="card"><div class="val">${totCheckouts}</div><div class="lbl">Pro Checkouts</div></div>
    <div class="card"><div class="val">${totLeads}</div><div class="lbl">Total Leads</div></div>
    <div class="card"><div class="val">${projects.length}</div><div class="lbl">Projects</div></div>
  </div>
  <div class="sec">
    <div class="sec-title">Project comparison — ${rangeLabel}</div>
    ${summary.length > 0 ? `
    <div class="tbl-wrap"><table class="resp-tbl">
      <thead><tr>
        <th>Project</th><th class="num">Views</th><th class="num">CTA Clicks</th>
        <th class="num">Signups</th><th class="num">Feedback</th>
        <th class="num">Pro Checkouts</th><th class="num">Leads</th><th class="num">Signup Rate</th>
      </tr></thead>
      <tbody>${summary.map(r => {
        const pUrl = viewQs('project', `&project=${encodeURIComponent(r.project)}`);
        const conv = r.views > 0 ? Math.round(r.signups/r.views*100) : 0;
        return `<tr>
          <td data-label="Project"><a href="${pUrl}" style="color:#15803d;font-weight:500">${esc(r.project)}</a></td>
          <td class="num" data-label="Views">${r.views}</td>
          <td class="num" data-label="CTA Clicks">${r.cta}</td>
          <td class="num" data-label="Signups">${r.signups}</td>
          <td class="num" data-label="Feedback">${r.feedback}</td>
          <td class="num" data-label="Pro Checkouts">${r.checkouts}</td>
          <td class="num" data-label="Leads">${leadMap[r.project]||0}</td>
          <td class="num muted" data-label="Signup Rate">${conv}%</td>
        </tr>`;
      }).join('')}</tbody>
    </table></div>` : '<p class="empty">No data recorded yet.</p>'}
  </div>
</div>`;
    return page('Overview', header, '', content, key, view, rangeQs);
  }

  // ── Project detail ─────────────────────────────────────────────
  const sel = params.get('project') || firstProject;

  const subnav = projects.length > 0 ? `
<div class="subnav">
  ${projects.map(p => `<a href="${viewQs('project','&project='+encodeURIComponent(p))}" class="pill${p===sel?' on':''}">${esc(p)}</a>`).join('')}
</div>` : '';

  const [
    { results: evts },
    { results: ctas },
    { results: funnel },
    { results: leads },
  ] = await Promise.all([
    db.prepare('SELECT event, COUNT(*) as cnt FROM events WHERE project=? AND ts>=? AND ts<=? GROUP BY event ORDER BY cnt DESC')
      .bind(sel, fromMs, toMs).all(),
    db.prepare("SELECT json_extract(data,'$.label') as label, COUNT(*) as cnt FROM events WHERE project=? AND event='cta_click' AND ts>=? AND ts<=? GROUP BY label ORDER BY cnt DESC LIMIT 20")
      .bind(sel, fromMs, toMs).all(),
    db.prepare("SELECT json_extract(data,'$.step') as step, COUNT(*) as cnt FROM events WHERE project=? AND event='premium_click' AND ts>=? AND ts<=? GROUP BY step")
      .bind(sel, fromMs, toMs).all(),
    db.prepare('SELECT email, source, message, created_at FROM leads WHERE project=? ORDER BY created_at DESC LIMIT 100')
      .bind(sel).all(),
  ]);

  const g     = (arr,k,v) => arr.find(r=>r[k]===v)?.cnt ?? 0;
  const pv    = g(evts,'event','page_view');
  const cta   = g(evts,'event','cta_click');
  const sups  = g(evts,'event','signup');
  const fbk   = g(evts,'event','feedback');
  const sc50  = g(evts,'event','scroll_50');
  const fview = g(funnel,'step','view');
  const fclk  = g(funnel,'step','click');
  const fchk  = g(funnel,'step','checkout');
  const fr    = (lbl,cnt,max) => {
    const pct = max>0 ? Math.round(cnt/max*100) : 0;
    return `<div class="fr"><div class="fl">${lbl}</div><div class="fc">${cnt}</div><div class="ft"><div class="fb" style="width:${pct}%"></div></div><div class="fp">${max>0?pct+'%':''}</div></div>`;
  };

  const content = `
<div class="main">
  <div class="cards">
    <div class="card"><div class="val">${pv}</div><div class="lbl">Page Views</div></div>
    <div class="card"><div class="val">${cta}</div><div class="lbl">CTA Clicks</div></div>
    <div class="card"><div class="val">${sups}</div><div class="lbl">Email Signups</div></div>
    <div class="card"><div class="val">${fbk}</div><div class="lbl">Feedback</div></div>
    <div class="card"><div class="val">${pv>0?Math.round(sc50/pv*100)+'%':'—'}</div><div class="lbl">Scroll 50%</div></div>
    <div class="card"><div class="val">${fchk}</div><div class="lbl">Pro Checkouts</div></div>
  </div>

  ${fview+fclk+fchk > 0 ? `
  <div class="sec">
    <div class="sec-title">Premium funnel</div>
    <div class="funnel">${fr('View',fview,fview)}${fr('Click',fclk,fview)}${fr('Checkout',fchk,fview)}</div>
  </div>` : ''}

  ${ctas.length > 0 ? `
  <div class="sec">
    <div class="sec-title">CTA breakdown</div>
    <div class="tbl-wrap"><table>
      <thead><tr><th>Button / Link</th><th class="num">Clicks</th></tr></thead>
      <tbody>${ctas.map(r=>`<tr><td>${esc(r.label||'(unknown)')}</td><td class="num">${r.cnt}</td></tr>`).join('')}</tbody>
    </table></div>
  </div>` : ''}

  ${leads.length > 0 ? `
  <div class="sec">
    <div class="sec-title">Leads — ${leads.length}</div>
    <div class="tbl-wrap"><table>
      <thead><tr><th>Email</th><th>Source</th><th>Message</th><th>Date</th></tr></thead>
      <tbody>${leads.map(l=>`<tr>
        <td style="font-weight:500">${esc(l.email||'—')}</td>
        <td><span class="tag${l.source==='signup'?' s':l.source==='feedback'?' f':l.source==='premium'?' p':''}">${esc(l.source||'—')}</span></td>
        <td class="msg">${esc(l.message||'—')}</td>
        <td class="muted">${(l.created_at||'').slice(0,10)}</td>
      </tr>`).join('')}</tbody>
    </table></div>
  </div>` : ''}

  <div class="sec">
    <div class="sec-title">All events</div>
    ${evts.length > 0 ? `
    <div class="tbl-wrap"><table>
      <thead><tr><th>Event</th><th class="num">Count</th></tr></thead>
      <tbody>${evts.map(e=>`<tr><td>${esc(e.event)}</td><td class="num">${e.cnt}</td></tr>`).join('')}</tbody>
    </table></div>` : '<p class="empty">No events recorded for this project and period.</p>'}
  </div>
</div>`;

  return page(esc(sel), header, subnav, content, key, view, rangeQs);
}

function page(title, header, subnav, content, key, view, rangeQs) {
  const js = `
function applyRange(){
  var f=document.getElementById('dp-from').value;
  var t=document.getElementById('dp-to').value;
  if(!f||!t||t<f)return;
  var proj=new URLSearchParams(location.search).get('project')||'';
  location.href='/dashboard?key='+encodeURIComponent('${key}')+'&view=${view}'+(proj?'&project='+encodeURIComponent(proj):'')+'&from='+f+'&to='+t;
}
document.getElementById('dp-from').addEventListener('change',applyRange);
document.getElementById('dp-to').addEventListener('change',applyRange);`;
  return new Response(`<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${title} — Spinup Analytics</title>
<style>${CSS}</style>
</head><body>${header}${subnav}${content}<script>${js}</script></body></html>`,
    { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
}

function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function isBot(ua) {
  const lower = ua.toLowerCase();
  return ['bot','crawler','spider','googlebot','bingbot','slurp','duckduckbot',
    'baidu','yandex','sogou','curl/','wget/','python-requests','libwww',
    'go-http-client','okhttp','axios/','facebookexternalhit','linkedinbot','twitterbot',
  ].some(p => lower.includes(p));
}
"""


def _update_keys_env(key: str, value: str) -> None:
    """Update or append a key=value line in keys.env."""
    text = KEYS_PATH.read_text()
    lines = text.splitlines()
    new_lines = []
    updated = False
    for line in lines:
        if line.startswith(f"{key}="):
            new_lines.append(f"{key}={value}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}={value}")
    KEYS_PATH.write_text("\n".join(new_lines) + "\n")


STANDARD_TLDS = [".com", ".io", ".dev", ".ai", ".org", ".xyz", ".app", ".net", ".eu"]  # Porkbun rate-limits checks; .ai ~$70/yr, skip


async def setup_cloudflare(email: str, global_api_key: str) -> str:
    """Use Global API Key to create a scoped token and auto-fill keys.env."""
    accounts = await cloudflare.get_accounts(email, global_api_key)
    if not accounts:
        return "No Cloudflare accounts found. Double-check your email and Global API Key."

    account = accounts[0]
    account_id = account["id"]
    account_name = account["name"]

    token = await cloudflare.create_scoped_token(account_id, email, global_api_key)

    _update_keys_env("CLOUDFLARE_API_TOKEN", token)
    _update_keys_env("CLOUDFLARE_ACCOUNT_ID", account_id)

    return (
        f"✓ Cloudflare configured!\n\n"
        f"  Account: {account_name}\n"
        f"  Account ID: {account_id}\n"
        f"  Scoped token: created and saved to keys.env\n\n"
        f"The MCP server config has been updated. You can now run create_zone for your domain."
    )


async def list_domains(c: SpinupConfig) -> str:
    domains = await porkbun.list_domains(c.porkbun_api_key, c.porkbun_secret_key)
    if not domains:
        return "No domains found in your Porkbun account."
    lines = [f"{len(domains)} domain(s) in your Porkbun account:\n"]
    for d in domains:
        status = d.get("status", "unknown")
        expires = d.get("expireDate", "?")[:10]
        lines.append(f"  {d['domain']}  —  {status}  (expires {expires})")
    return "\n".join(lines)


async def check_domain(domain: str, c: SpinupConfig) -> str:
    result = await porkbun.check_availability(domain, c.porkbun_api_key, c.porkbun_secret_key)
    if result["available"]:
        price = result["price"] or "unknown"
        return f'Domain "{domain}" is available! Price: {price} USD/year'
    return f'Domain "{domain}" is not available.'


async def find_domain(names: list[str], c: SpinupConfig, ctx: object | None = None) -> str:
    """Check multiple name variations across all standard TLDs sequentially."""
    import asyncio

    def clean(n: str) -> str:
        return n.lower().strip().rstrip(".").split(".")[0]

    clean_names = [clean(n) for n in names if n.strip()]
    combos = [(name, tld) for name in clean_names for tld in STANDARD_TLDS]
    total = len(combos)

    available: list[tuple[str, str | None]] = []
    taken: list[str] = []

    for i, (name, tld) in enumerate(combos):
        domain = f"{name}{tld}"

        if ctx and hasattr(ctx, "report_progress"):
            await ctx.report_progress(i, total, f"Checking {domain}...")  # type: ignore

        try:
            result = await porkbun.check_availability(domain, c.porkbun_api_key, c.porkbun_secret_key)
            if result["available"]:
                available.append((domain, result.get("price")))
            else:
                taken.append(domain)
        except Exception:
            taken.append(domain)

        if i < total - 1:
            await asyncio.sleep(2)  # Porkbun rate limit: stay safe with 2s between calls

    if not available:
        return "No available domains found for any of those names. Suggest different names and I'll check again."

    lines = ["Available:\n"]
    for domain, price in available:
        lines.append(f"  ✓  {domain}  —  ${price}/yr" if price else f"  ✓  {domain}")

    lines.append(f"\n({len(taken)} taken)")
    lines.append("\nWhich one do you want to register, or shall I check more names?")
    return "\n".join(lines)


async def register_domain(domain: str, c: SpinupConfig, confirm: bool = False) -> str:
    avail = await porkbun.check_availability(domain, c.porkbun_api_key, c.porkbun_secret_key)
    if not avail["available"]:
        return f'Domain "{domain}" is not available for registration.'

    price_str = avail["price"] or "unknown"
    price_cents = avail["price_cents"]
    min_duration = avail.get("min_duration", 1)
    total = f"${float(price_str) * min_duration:.2f}" if avail["price"] else "unknown"

    if not confirm:
        return (
            f'Ready to register "{domain}".\n\n'
            f'  Price:   ${price_str}/yr\n'
            f'  Duration: {min_duration} year(s)\n'
            f'  Total:   {total} — charged to your Porkbun account\n\n'
            f'Reply "yes" to confirm, or "no" to cancel.'
        )

    await porkbun.register_domain(domain, c.porkbun_api_key, c.porkbun_secret_key, price_cents or 0)

    lines = [f'✓ Domain "{domain}" registered!']

    if c.cloudflare_api_token and c.cloudflare_account_id:
        try:
            zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
            if not zone:
                created = await cloudflare.create_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
                zone = {"zone_id": created["zone_id"], "status": "pending", "nameservers": created["nameservers"]}
            await porkbun.update_nameservers(domain, zone["nameservers"], c.porkbun_api_key, c.porkbun_secret_key)
            ns = ", ".join(zone["nameservers"])
            lines.append(f'✓ Cloudflare zone created (ID: {zone["zone_id"]})')
            lines.append(f'✓ Nameservers set to: {ns}')
            lines.append('\nDNS propagation may take 5-30 minutes. Use get_status to check.')
        except Exception as e:
            lines.append(f'\nCloudflare setup failed: {e}')
            lines.append('Domain is registered. Add Cloudflare keys to keys.env and run create_zone manually.')
    else:
        lines.append('\nNo Cloudflare keys configured — domain registered but DNS not set up.')
        lines.append('Add CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID to keys.env, then run create_zone.')

    return "\n".join(lines)


async def create_zone(domain: str, c: SpinupConfig) -> str:
    existing = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    if existing:
        zone = existing
    else:
        zone = await cloudflare.create_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)

    ns = zone["nameservers"]
    lines = [
        f'✓ Cloudflare zone ready for "{domain}"',
        f'  Zone ID: {zone["zone_id"]}',
        f'  Nameservers: {", ".join(ns)}',
    ]

    if c.porkbun_api_key and c.porkbun_secret_key:
        try:
            await porkbun.update_nameservers(domain, ns, c.porkbun_api_key, c.porkbun_secret_key)
            lines.append("✓ Porkbun nameservers updated — DNS propagation takes 5-30 min")
        except Exception as e:
            lines.append(f"✗ Porkbun nameserver update failed: {e}")
    else:
        lines.append(f'  → Set these nameservers manually in your registrar')

    return "\n".join(lines)


async def deploy_static(domain: str, directory: str, c: SpinupConfig) -> str:
    """Deploy a local static directory to Cloudflare Pages via wrangler, then attach the custom domain.
    The wrangler upload runs in a background process so this tool returns quickly (no timeout).
    Upload progress is written to /tmp/wrangler_deploy_<project>.log — tail that file to monitor."""
    import asyncio
    import os
    from pathlib import Path

    dir_path = Path(directory).expanduser().resolve()
    if not dir_path.is_dir():
        return f"Directory not found: {dir_path}"

    project_name = domain.replace(".", "-")
    log_path = f"/tmp/wrangler_deploy_{project_name}.log"

    # Create project if it doesn't exist (fast)
    try:
        project = await cloudflare.create_pages_project_direct(project_name, c.cloudflare_api_token, c.cloudflare_account_id)
        subdomain = project["subdomain"]
    except Exception as e:
        if "already exists" in str(e).lower() or "taken" in str(e).lower():
            subdomain = f"{project_name}.pages.dev"
        else:
            return f"Failed to create Pages project: {e}"

    # Launch wrangler in the background — don't await completion so we return before Cursor times out.
    # The subprocess keeps running independently; logs go to log_path.
    env = {
        **os.environ,
        "CLOUDFLARE_API_TOKEN": c.cloudflare_api_token,
        "CLOUDFLARE_ACCOUNT_ID": c.cloudflare_account_id,
    }
    log_file = open(log_path, "w")
    proc = await asyncio.create_subprocess_exec(
        "wrangler", "pages", "deploy", str(dir_path),
        "--project-name", project_name,
        "--branch", "main",
        "--commit-dirty=true",
        env=env,
        stdout=log_file,
        stderr=asyncio.subprocess.STDOUT,
    )
    log_file.close()  # Python releases its handle; the child process keeps the fd open

    # Wait up to 3 s to catch immediate startup errors (bad token, missing dir, etc.)
    try:
        await asyncio.wait_for(proc.wait(), timeout=3)
        output = Path(log_path).read_text()
        if proc.returncode != 0:
            return f"wrangler deploy failed:\n{output}"
        # Completed very fast (small site)
        lines = [f"✓ Deployed to https://{subdomain}  (project: {project_name})"]
    except asyncio.TimeoutError:
        # Still uploading — normal for larger bundles
        lines = [
            f"⏳ Wrangler upload running in background (PID {proc.pid})",
            f"   Monitor progress:  tail -f {log_path}",
            f"   Pages URL:         https://{subdomain}",
        ]

    # Attach custom domain + CNAME (fast, idempotent — fine to run before upload finishes)
    zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    if zone:
        try:
            await cloudflare.add_custom_domain(project_name, domain, c.cloudflare_api_token, c.cloudflare_account_id)
            lines.append(f"✓ Custom domain {domain} attached to Pages project")
        except Exception as e:
            lines.append(f"✓ Custom domain {domain} already attached" if "already" in str(e).lower() else f"✗ Custom domain: {e}")

        try:
            await cloudflare.add_dns_record(
                zone["zone_id"], "CNAME", domain, f"{project_name}.pages.dev",
                c.cloudflare_api_token, c.cloudflare_account_id,
            )
            lines.append(f"✓ CNAME {domain} → {project_name}.pages.dev")
        except Exception as e:
            lines.append(f"✓ CNAME already exists" if "already exists" in str(e).lower() else f"✗ CNAME: {e}")

        lines.append(f"  Live at: https://{domain}  (once upload finishes + SSL provisions)")
    else:
        lines.append(f"  No Cloudflare zone for {domain} — run create_zone first")

    return "\n".join(lines)


async def deploy_repo(domain: str, repo_url: str, c: SpinupConfig, production_branch: str = "main") -> str:
    project_name = domain.replace(".", "-")
    project = await cloudflare.create_pages_project(
        project_name, repo_url, c.cloudflare_api_token, c.cloudflare_account_id, production_branch
    )

    lines = [
        f'Cloudflare Pages project created: {project["project_name"]}',
        f'Pages subdomain: https://{project["subdomain"]}',
    ]

    zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    if zone:
        try:
            await cloudflare.add_dns_record(
                zone["zone_id"], "CNAME", domain, project["subdomain"],
                c.cloudflare_api_token, c.cloudflare_account_id
            )
            lines.append(f"CNAME record added for {domain}")
        except Exception:
            lines.append(f"CNAME record may already exist for {domain}")
        try:
            await cloudflare.add_custom_domain(project_name, domain, c.cloudflare_api_token, c.cloudflare_account_id)
            lines.append(f"Custom domain {domain} added to Pages project")
        except Exception:
            lines.append(f"Custom domain {domain} may already be linked")
    else:
        lines.append(f"No Cloudflare zone found for {domain} — run create_zone first")

    lines.append("\nDeployment will start automatically from GitHub. Use get_status to monitor.")
    return "\n".join(lines)


async def setup_analytics(domain: str, c: SpinupConfig) -> str:
    if not c.umami_script_url:
        return (
            "No analytics configured. Add UMAMI_SCRIPT_URL to your keys.env file to enable it."
        )
    snippet = f'<script defer src="{c.umami_script_url}" data-website-id="{c.umami_website_id}"></script>'
    return (
        f"Analytics snippet for {domain}:\n\n"
        f"{snippet}\n\n"
        "Add this to the <head> of your site."
    )


async def get_status(domain: str, c: SpinupConfig) -> str:
    project_name = domain.replace(".", "-")
    lines = [f"Status for {domain}:", ""]

    try:
        zone = await cloudflare.get_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
        if zone:
            lines.append(f'Cloudflare Zone: {zone["status"]} (ID: {zone["zone_id"]})')
            lines.append(f'Nameservers: {", ".join(zone["nameservers"])}')
        else:
            lines.append("Cloudflare Zone: not found")
    except Exception:
        lines.append("Cloudflare Zone: error checking")

    try:
        dep = await cloudflare.get_deployment_status(project_name, c.cloudflare_api_token, c.cloudflare_account_id)
        lines.append(f'Pages Deployment: {dep["stage"]}')
        if dep["url"]:
            lines.append(f'Preview URL: {dep["url"]}')
    except Exception:
        lines.append("Pages Deployment: no project found")

    try:
        ns = await porkbun.get_nameservers(domain, c.porkbun_api_key, c.porkbun_secret_key)
        lines.append(f"Porkbun Nameservers: {', '.join(ns) if ns else 'unknown'}")
    except Exception:
        lines.append("Porkbun: domain not found or not managed here")

    return "\n".join(lines)


async def setup_analytics_infra(c: SpinupConfig) -> str:
    """Step 1 of analytics setup: create the Cloudflare D1 database and apply the schema.
    Fast (~5s). After this completes, run deploy_tracking_worker to deploy the worker."""
    import secrets

    if not c.cloudflare_api_token or not c.cloudflare_account_id:
        return "Cloudflare credentials not configured. Run setup_cloudflare first."

    lines: list[str] = []

    # ── 1. Dashboard key ─────────────────────────────────────
    dashboard_key = c.analytics_dashboard_key or secrets.token_urlsafe(24)
    if not c.analytics_dashboard_key:
        _update_keys_env("ANALYTICS_DASHBOARD_KEY", dashboard_key)

    # ── 2. D1 database ───────────────────────────────────────
    db_id = c.cloudflare_d1_database_id
    if not db_id:
        existing = await cloudflare.list_d1_databases(c.cloudflare_api_token, c.cloudflare_account_id)
        match = next((d for d in existing if d["name"] == "spinup-analytics"), None)
        if match:
            db_id = match["uuid"]
            lines.append(f"✓ D1 database already exists (ID: {db_id})")
        else:
            db = await cloudflare.create_d1_database("spinup-analytics", c.cloudflare_api_token, c.cloudflare_account_id)
            db_id = db["uuid"]
            lines.append(f"✓ D1 database created: spinup-analytics (ID: {db_id})")
        _update_keys_env("CLOUDFLARE_D1_DATABASE_ID", db_id)
    else:
        lines.append(f"✓ Using existing D1 database (ID: {db_id})")

    # ── 3. Apply schema via wrangler ──────────────────────────
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        tmp_path.joinpath("schema.sql").write_text(D1_SCHEMA)
        # wrangler needs a minimal toml even for d1 execute
        tmp_path.joinpath("wrangler.toml").write_text(
            f'name = "spinup-tracking"\nmain = "worker.js"\ncompatibility_date = "2024-01-01"\n'
            f'\n[[d1_databases]]\nbinding = "DB"\ndatabase_name = "spinup-analytics"\ndatabase_id = "{db_id}"\n'
        )
        tmp_path.joinpath("worker.js").write_text("export default { fetch: () => new Response('ok') };")

        env = {
            **os.environ,
            "CLOUDFLARE_API_TOKEN": c.cloudflare_api_token,
            "CLOUDFLARE_ACCOUNT_ID": c.cloudflare_account_id,
        }

        # Apply schema via wrangler (D1 REST API has no /exec endpoint)
        schema_proc = await asyncio.create_subprocess_exec(
            "wrangler", "d1", "execute", "spinup-analytics",
            "--file", str(tmp_path / "schema.sql"), "--remote",
            env=env, cwd=tmp,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        s_out, s_err = await asyncio.wait_for(schema_proc.communicate(), timeout=60)
        if schema_proc.returncode != 0:
            lines.append(f"✗ Schema error:\n{(s_out + s_err).decode()}")
            return "\n".join(lines)
        lines.append("✓ Schema applied (events + leads tables)")

    lines.append("")
    lines.append("D1 setup complete. Now run deploy_tracking_worker to deploy the worker.")
    if dashboard_key:
        lines.append(f"Dashboard key: {dashboard_key}")
    return "\n".join(lines)


async def deploy_tracking_worker(c: SpinupConfig, tracking_hostname: str = "") -> str:
    """Step 2 of analytics setup: deploy the tracking worker to Cloudflare Workers.
    Takes ~25s. Optionally pass tracking_hostname (e.g. 'track.getspinup.xyz') to serve
    the worker on your own domain instead of the default *.workers.dev URL."""
    import asyncio
    import tempfile
    import os
    from pathlib import Path

    if not c.cloudflare_api_token or not c.cloudflare_account_id:
        return "Cloudflare credentials not configured. Run setup_cloudflare first."
    if not c.cloudflare_d1_database_id:
        return "D1 database not configured. Run setup_analytics_infra first."

    dashboard_key = c.analytics_dashboard_key
    if not dashboard_key:
        return "Dashboard key not set. Run setup_analytics_infra first."

    db_id = c.cloudflare_d1_database_id
    lines: list[str] = []

    workers_dev_line = "workers_dev = false" if tracking_hostname else "workers_dev = true"
    wrangler_toml = f"""name = "spinup-tracking"
main = "worker.js"
compatibility_date = "2024-01-01"
{workers_dev_line}

[vars]
DASHBOARD_KEY = "{dashboard_key}"

[[d1_databases]]
binding       = "DB"
database_name = "spinup-analytics"
database_id   = "{db_id}"
"""

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        tmp_path.joinpath("worker.js").write_text(TRACKING_WORKER_JS)
        tmp_path.joinpath("wrangler.toml").write_text(wrangler_toml)

        env = {
            **os.environ,
            "CLOUDFLARE_API_TOKEN": c.cloudflare_api_token,
            "CLOUDFLARE_ACCOUNT_ID": c.cloudflare_account_id,
        }

        proc = await asyncio.create_subprocess_exec(
            "wrangler", "deploy",
            env=env, cwd=tmp,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
        output = (stdout + stderr).decode()

    if proc.returncode != 0:
        lines.append(f"✗ Worker deploy failed:\n{output}")
        lines.append("\nIf you see a permissions error, re-run setup_cloudflare to refresh your token.")
        return "\n".join(lines)

    lines.append("✓ Tracking worker deployed: spinup-tracking")

    if tracking_hostname:
        hostname = tracking_hostname.removeprefix("https://").removeprefix("http://").rstrip("/")
        apex = ".".join(hostname.split(".")[-2:])
        try:
            zone = await cloudflare.get_zone(apex, c.cloudflare_api_token, c.cloudflare_account_id)
            if not zone:
                lines.append(f"✗ No Cloudflare zone found for {apex} — run create_zone first")
                worker_url = c.tracking_worker_url or f"https://spinup-tracking.<subdomain>.workers.dev"
            else:
                await cloudflare.add_worker_domain(
                    hostname, "spinup-tracking", zone["zone_id"],
                    c.cloudflare_api_token, c.cloudflare_account_id
                )
                worker_url = f"https://{hostname}"
                lines.append(f"✓ Custom domain attached: {worker_url}")
        except Exception as e:
            lines.append(f"✗ Custom domain setup failed: {e}")
            worker_url = c.tracking_worker_url or f"https://spinup-tracking.<subdomain>.workers.dev"
    else:
        try:
            subdomain = await cloudflare.get_workers_subdomain(c.cloudflare_api_token, c.cloudflare_account_id)
            worker_url = f"https://spinup-tracking.{subdomain}.workers.dev"
        except Exception:
            worker_url = c.tracking_worker_url or f"https://spinup-tracking.<subdomain>.workers.dev"

    _update_keys_env("TRACKING_WORKER_URL", worker_url)

    dashboard_url = f"{worker_url}/dashboard?key={dashboard_key}"
    _update_keys_env("ANALYTICS_DASHBOARD_URL", dashboard_url)

    lines.append(f"✓ Worker URL: {worker_url}")
    lines.append(f"✓ Dashboard: {dashboard_url}")
    lines.append("")
    lines.append("Bookmark your analytics dashboard:")
    lines.append(f"  {dashboard_url}")
    lines.append("")
    lines.append("Add tracking to your landing page config.ts:")
    lines.append(f'  trackingWorkerUrl: "{worker_url}",')

    return "\n".join(lines)


async def get_analytics(project: str, c: SpinupConfig, period: str = "7d") -> str:
    """Fetch visit, CTA, signup, feedback and premium funnel stats from D1."""
    if not c.cloudflare_d1_database_id:
        return "D1 database not configured. Run setup_analytics_infra first."

    db_id = c.cloudflare_d1_database_id
    tok   = c.cloudflare_api_token
    acct  = c.cloudflare_account_id

    # Period → milliseconds ago
    periods = {"1d": 86_400_000, "7d": 604_800_000, "30d": 2_592_000_000, "90d": 7_776_000_000}
    ms = periods.get(period, periods["7d"])

    async def q(sql: str, params: list) -> list[dict]:
        try:
            return await cloudflare.query_d1(db_id, sql, params, tok, acct)
        except Exception:
            return []

    now_ms = "CAST(strftime('%s','now') * 1000 AS INTEGER)"

    # Page views
    views_rows = await q(
        f"SELECT COUNT(*) as n FROM events WHERE project=? AND event='page_view' AND ts > ({now_ms} - ?)",
        [project, ms]
    )
    views = views_rows[0]["n"] if views_rows else "?"

    # Unique sessions (approximate by distinct URL+ts bucket)
    cta_rows = await q(
        f"SELECT json_extract(data,'$.label') as label, COUNT(*) as n FROM events "
        f"WHERE project=? AND event='cta_click' AND ts > ({now_ms} - ?) "
        f"GROUP BY label ORDER BY n DESC LIMIT 8",
        [project, ms]
    )

    # Signups
    signup_rows = await q(
        "SELECT COUNT(*) as n FROM leads WHERE project=? AND source='signup'", [project]
    )
    signups = signup_rows[0]["n"] if signup_rows else "?"

    # Feedback
    feedback_rows = await q(
        "SELECT COUNT(*) as n FROM leads WHERE project=? AND source='feedback'", [project]
    )
    feedbacks = feedback_rows[0]["n"] if feedback_rows else "?"

    # Premium funnel
    funnel_rows = await q(
        f"SELECT json_extract(data,'$.step') as step, COUNT(*) as n FROM events "
        f"WHERE project=? AND event='premium_click' AND ts > ({now_ms} - ?) "
        f"GROUP BY step",
        [project, ms]
    )
    funnel = {r["step"]: r["n"] for r in funnel_rows}

    lines = [f"Analytics for '{project}' — last {period}", ""]
    lines.append(f"  Page views:      {views}")
    lines.append(f"  Email signups:   {signups} (all time)")
    lines.append(f"  Feedback sent:   {feedbacks} (all time)")
    lines.append("")
    lines.append("  Premium funnel:")
    lines.append(f"    Section views: {funnel.get('view', 0)}")
    lines.append(f"    CTA clicks:    {funnel.get('click', 0)}")
    lines.append(f"    Checkout attempts: {funnel.get('checkout', 0)}  ← real payment intent")
    if cta_rows:
        lines.append("")
        lines.append("  Top CTA buttons clicked:")
        for r in cta_rows:
            lines.append(f"    {r['label'] or 'unknown':30s} {r['n']}")

    return "\n".join(lines)


async def teardown(domain: str, c: SpinupConfig, confirm: bool = False) -> str:
    if not confirm:
        return (
            f'This will permanently delete the Cloudflare zone and Pages project for "{domain}".\n\n'
            f'Reply "yes" to confirm teardown, or "no" to cancel.'
        )


    project_name = domain.replace(".", "-")
    errors: list[str] = []

    try:
        await cloudflare.delete_pages_project(project_name, c.cloudflare_api_token, c.cloudflare_account_id)
    except Exception as e:
        errors.append(f"Pages project: {e}")

    try:
        await cloudflare.delete_zone(domain, c.cloudflare_api_token, c.cloudflare_account_id)
    except Exception as e:
        errors.append(f"Zone: {e}")

    if errors:
        return (
            "Teardown completed with errors:\n"
            + "\n".join(errors)
            + "\n\nNote: Domain registration at Porkbun cannot be reversed via API."
        )
    return (
        f'Teardown complete for "{domain}". Zone and Pages project deleted.\n\n'
        "Note: Domain registration at Porkbun cannot be reversed via API."
    )
