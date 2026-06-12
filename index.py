# ============================================================
#  api/index.py  — AI Traffic Control Dashboard
#  Deploy on Vercel (free). No hardware needed.
#  Simulation auto-runs. Claude AI makes real decisions.
# ============================================================

from flask import Flask, request, jsonify, render_template_string
import anthropic, json, time, os, sqlite3, random, math

app    = Flask(__name__)
APIKEY = os.environ.get("ANTHROPIC_API_KEY", "")
DB     = "/tmp/traffic.db"

LANE_NAMES = ["North", "South", "East", "West"]

# ── database ────────────────────────────────────────────────
def init_db():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS log(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT, source TEXT,
        v0 INT, v1 INT, v2 INT, v3 INT,
        d0 REAL, d1 REAL, d2 REAL, d3 REAL,
        green INT,
        t0 INT, t1 INT, t2 INT, t3 INT,
        reason TEXT)""")
    c.commit(); c.close()

def db_save(density, dist, green, times, reason, src="SIM"):
    c = sqlite3.connect(DB)
    c.execute("INSERT INTO log VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (time.strftime("%Y-%m-%d %H:%M:%S"), src,
         density[0],density[1],density[2],density[3],
         round(dist[0],1),round(dist[1],1),round(dist[2],1),round(dist[3],1),
         green, times[0],times[1],times[2],times[3], reason))
    c.commit(); c.close()

def db_logs(n=25):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    rows = c.execute("SELECT * FROM log ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    c.close(); return [dict(r) for r in rows]

def db_stats():
    c = sqlite3.connect(DB)
    r = c.execute("""SELECT COUNT(*) total,
        SUM(v0+v1+v2+v3) detections,
        AVG(t0) a0, AVG(t1) a1, AVG(t2) a2, AVG(t3) a3,
        SUM(CASE WHEN source='SIM' THEN 1 ELSE 0 END) sims,
        SUM(CASE WHEN source='ESP32' THEN 1 ELSE 0 END) hw
        FROM log""").fetchone()
    c.close()
    return dict(r) if r else {}

def db_chart_data():
    """Last 30 rows for charts — vehicle count and avg green time per lane"""
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    rows = c.execute("SELECT * FROM log ORDER BY id DESC LIMIT 30").fetchall()
    c.close()
    rows = list(reversed([dict(r) for r in rows]))
    labels   = [r["ts"][11:16] for r in rows]
    v_totals = [r["v0"]+r["v1"]+r["v2"]+r["v3"] for r in rows]
    t_lanes  = [[r["t0"]//1000,r["t1"]//1000,r["t2"]//1000,r["t3"]//1000] for r in rows]
    # per-lane vehicle history
    vl = [[r["v0"] for r in rows],[r["v1"] for r in rows],
          [r["v2"] for r in rows],[r["v3"] for r in rows]]
    # distance history
    dl = [[r["d0"] for r in rows],[r["d1"] for r in rows],
          [r["d2"] for r in rows],[r["d3"] for r in rows]]
    return {"labels":labels,"v_totals":v_totals,
            "t_lanes":t_lanes,"vl":vl,"dl":dl}

# ── simulation ───────────────────────────────────────────────
_state = {"green":0,"cycle":0}

def sim_sensors():
    h = int(time.strftime("%H"))
    if   7<=h<=9 or 17<=h<=19: base,bdist = 0.88, 14.0
    elif 22<=h or h<=5:         base,bdist = 0.12, 310.0
    else:                       base,bdist = 0.60,  42.0
    density=[]; dist=[]
    for _ in range(4):
        p = min(0.95, base+random.uniform(-0.18,0.18))
        v = 1 if random.random()<p else 0
        density.append(v)
        d = bdist+random.uniform(-10,10) if v else 310+random.uniform(-20,20)
        dist.append(max(6.0, round(d,1)))
    return density, dist

def sim_cycle():
    density, dist = sim_sensors()
    g = _state["green"]
    times, reason = ai_decide(density, dist, g)
    db_save(density, dist, g, times, reason, "SIM")
    _state["green"] = (g+1)%4
    _state["cycle"] += 1

# ── AI decision ──────────────────────────────────────────────
def ai_decide(density, dist, cur):
    if not APIKEY:
        times=[]
        for i in range(4):
            if density[i] and dist[i]<20:  times.append(9000)
            elif density[i] and dist[i]<55: times.append(6500)
            elif density[i]:                times.append(4500)
            else:                           times.append(3000)
        veh=[str(i+1) for i in range(4) if density[i]]
        return times,"Rule-based: vehicles on lane(s) {}.".format(",".join(veh) if veh else "none")
    try:
        client = anthropic.Anthropic(api_key=APIKEY)
        info = "\n".join(["  Lane {} ({}): vehicle={}, distance={:.1f}cm".format(
            i,LANE_NAMES[i],"YES" if density[i] else "NO",dist[i]) for i in range(4)])
        prompt = """You are an AI traffic signal controller.
Sensor data:
{}
Currently green: Lane {} ({})
Assign green duration (ms) per lane. Rules:
- Vehicle + dist<20cm → 8000-10000ms
- Vehicle + dist 20-60cm → 5000-7000ms
- Vehicle + dist>60cm → 3500-5000ms
- No vehicle → 3000ms
Reply ONLY valid JSON: {{"greenTime":[l0,l1,l2,l3],"reason":"one sentence"}}""".format(
            info, cur, LANE_NAMES[cur])
        msg = client.messages.create(model="claude-sonnet-4-20250514",
            max_tokens=200, messages=[{"role":"user","content":prompt}])
        raw = msg.content[0].text.strip().replace("```json","").replace("```","")
        res = json.loads(raw)
        times = [max(3000,min(10000,int(t))) for t in res["greenTime"]]
        return times, res.get("reason","AI optimised.")
    except Exception as e:
        return [5000,5000,5000,5000],"Fallback (error: {})".format(str(e)[:50])

# ── HTML ─────────────────────────────────────────────────────
PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="6">
<title>AI Traffic System</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
:root{
  --bg:#07111f;--bg2:#0d1f35;--bg3:#112240;
  --border:#1a3556;--text:#e2e8f0;--muted:#4a6080;
  --blue:#38bdf8;--green:#22c55e;--red:#ef4444;
  --yellow:#eab308;--purple:#a78bfa;
}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-family:'Segoe UI',Arial,sans-serif;padding:16px;min-height:100vh}
/* header */
.hdr{text-align:center;margin-bottom:20px}
.hdr h1{font-size:1.55rem;color:var(--blue);letter-spacing:.02em}
.hdr p{color:var(--muted);font-size:.8rem;margin-top:3px}
.live-pill{display:inline-flex;align-items:center;gap:5px;background:#0a1e33;
  border:1px solid var(--blue);color:var(--blue);font-size:.7rem;font-weight:700;
  padding:3px 12px;border-radius:20px;margin-top:6px;text-transform:uppercase;letter-spacing:.06em}
.dot{width:7px;height:7px;border-radius:50%;background:var(--green);
  animation:blink 1.2s ease-in-out infinite}
@keyframes blink{0%,100%{opacity:1}50%{opacity:.3}}
/* stat row */
.stats{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-bottom:20px}
.stat{background:var(--bg2);border:1px solid var(--border);border-radius:12px;
  padding:12px 20px;text-align:center;min-width:100px}
.stat .v{font-size:1.45rem;font-weight:700;color:var(--blue)}
.stat .l{font-size:.65rem;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;margin-top:2px}
/* two col layout */
.two{display:grid;grid-template-columns:340px 1fr;gap:16px;margin-bottom:20px;align-items:start}
/* intersection */
.isec-wrap{background:var(--bg2);border:1px solid var(--border);border-radius:14px;padding:16px}
.isec-wrap h2{font-size:.85rem;color:var(--blue);margin-bottom:12px;text-transform:uppercase;letter-spacing:.06em}
.isec{position:relative;width:308px;height:308px;background:#0a1624;border-radius:12px;border:1px solid var(--border)}
.road-h{position:absolute;top:50%;left:0;transform:translateY(-50%);width:100%;height:76px;background:#121f30}
.road-v{position:absolute;left:50%;top:0;transform:translateX(-50%);height:100%;width:76px;background:#121f30}
.road-h::after{content:'';position:absolute;top:50%;left:0;width:100%;height:2px;background:var(--yellow);opacity:.35;transform:translateY(-50%)}
.road-v::after{content:'';position:absolute;left:50%;top:0;height:100%;width:2px;background:var(--yellow);opacity:.35;transform:translateX(-50%)}
.tl{position:absolute;display:flex;flex-direction:column;align-items:center}
.tl.N{top:10px;left:50%;transform:translateX(-50%)}
.tl.S{bottom:10px;left:50%;transform:translateX(-50%)}
.tl.E{right:10px;top:50%;transform:translateY(-50%)}
.tl.W{left:10px;top:50%;transform:translateY(-50%)}
.tlb{background:#050d16;border:1px solid #1a2a3a;border-radius:5px;padding:4px;display:flex;flex-direction:column;gap:3px}
.b{width:13px;height:13px;border-radius:50%;opacity:.15;transition:opacity .4s,box-shadow .4s}
.b.r{background:var(--red)}.b.y{background:var(--yellow)}.b.g{background:var(--green)}
.b.r.on{opacity:1;box-shadow:0 0 7px var(--red)}.b.g.on{opacity:1;box-shadow:0 0 7px var(--green)}
.lbl{font-size:.58rem;color:var(--muted);font-weight:700;text-transform:uppercase;margin-top:2px}
.car{position:absolute;font-size:15px;transition:opacity .3s}
.car.N{top:86px;left:50%;transform:translateX(-50%)}
.car.S{bottom:86px;left:50%;transform:translateX(-50%)}
.car.E{right:86px;top:50%;transform:translateY(-50%)}
.car.W{left:86px;top:50%;transform:translateY(-50%)}
/* lane cards */
.cards{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
.card{background:var(--bg2);border:2px solid var(--border);border-radius:12px;padding:14px 12px;transition:border-color .4s,box-shadow .4s}
.card.green{border-color:var(--green);box-shadow:0 0 18px rgba(34,197,94,.12)}
.card-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}
.card-head h3{font-size:.78rem;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.badge{font-size:.65rem;font-weight:700;padding:2px 9px;border-radius:10px;letter-spacing:.05em}
.badge.g{background:#052e16;color:#4ade80;border:1px solid #166534}
.badge.r{background:#1c0505;color:#f87171;border:1px solid #7f1d1d}
.tl-mini{display:flex;gap:4px;margin-bottom:8px;justify-content:center}
.bm{width:12px;height:12px;border-radius:50%;opacity:.15;transition:opacity .3s}
.bm.lit{opacity:1}.bm.br{background:var(--red)}.bm.by{background:var(--yellow)}.bm.bg{background:var(--green)}
.bm.bg.lit{box-shadow:0 0 6px var(--green)}.bm.br.lit{box-shadow:0 0 5px var(--red)}
.row{display:flex;justify-content:space-between;font-size:.73rem;color:var(--muted);margin:2px 0}
.row span{color:var(--text);font-weight:600}
.row span.g{color:var(--green)}.row span.r{color:var(--red)}
/* charts section */
.charts{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:20px}
.chart-card{background:var(--bg2);border:1px solid var(--border);border-radius:14px;padding:16px}
.chart-card h3{font-size:.8rem;color:var(--blue);margin-bottom:12px;text-transform:uppercase;letter-spacing:.06em}
.chart-card canvas{max-height:180px}
.chart-wide{grid-column:1/-1}
/* log */
.log-card{background:var(--bg2);border:1px solid var(--border);border-radius:14px;padding:16px}
.log-card h2{color:var(--blue);font-size:.9rem;margin-bottom:12px;display:flex;align-items:center;gap:8px}
.chip{background:#0d2040;border:1px solid #1a5080;color:#7dd3fc;font-size:.62rem;padding:2px 8px;border-radius:8px}
table{width:100%;border-collapse:collapse;font-size:.75rem}
th{color:var(--muted);padding:5px 8px;border-bottom:1px solid var(--border);text-align:left;font-size:.62rem;text-transform:uppercase;letter-spacing:.06em}
td{padding:7px 8px;border-bottom:1px solid #0a1628;color:#94a3b8;vertical-align:top}
tr:hover td{background:#0a1628}
.ai{color:#7dd3fc;font-style:italic}
.ssim{color:var(--purple);font-size:.62rem;font-weight:700}
.shw{color:var(--green);font-size:.62rem;font-weight:700}
.tg{color:var(--green);font-weight:700}
/* responsive */
@media(max-width:780px){
  .two{grid-template-columns:1fr}
  .isec{width:100%;height:280px}
  .charts{grid-template-columns:1fr}
  .chart-wide{grid-column:1}
}
@media(max-width:480px){.cards{grid-template-columns:1fr}.stats .stat{min-width:80px;padding:8px 12px}}
</style>
</head>
<body>

<div class="hdr">
  <h1>🚦 AI Traffic Control System</h1>
  <p>ESP32-WROOM · STM32 · IR Sensors · HC-SR04 · Claude AI · Vercel</p>
  <span class="live-pill"><span class="dot"></span>
    {% if sim %}Simulation active — refreshes every 6s{% else %}Live hardware mode{% endif %}
  </span>
</div>

<!-- stats -->
{% set s = stats %}
<div class="stats">
  <div class="stat"><div class="v">{{ s.total or 0 }}</div><div class="l">Cycles</div></div>
  <div class="stat"><div class="v">{{ s.detections or 0 }}</div><div class="l">Vehicles</div></div>
  <div class="stat"><div class="v">{{ s.sims or 0 }}</div><div class="l">Simulated</div></div>
  <div class="stat"><div class="v">{{ s.hw or 0 }}</div><div class="l">Hardware</div></div>
  <div class="stat">
    <div class="v" style="color:{% if apikey %}var(--green){% else %}#fb923c{% endif %}">
      {% if apikey %}ON{% else %}Rules{% endif %}
    </div>
    <div class="l">Claude AI</div>
  </div>
  <div class="stat">
    <div class="v" style="font-size:1rem">
      {% if s.a0 %}{{ (s.a0/1000)|round(1) }}s{% else %}—{% endif %}
    </div>
    <div class="l">Avg N green</div>
  </div>
</div>

{% set latest = logs[0] if logs else None %}
{% set gl = latest.green if latest else 0 %}

<!-- intersection + cards -->
<div class="two">
  <div class="isec-wrap">
    <h2>Live intersection view</h2>
    <div class="isec">
      <div class="road-h"></div><div class="road-v"></div>
      {% for i,d in [(0,'N'),(1,'S'),(2,'E'),(3,'W')] %}
      <div class="tl {{d}}">
        <div class="tlb">
          <div class="b r {% if gl!=i %}on{% endif %}"></div>
          <div class="b y"></div>
          <div class="b g {% if gl==i %}on{% endif %}"></div>
        </div>
        <div class="lbl">{{d}}</div>
      </div>
      {% endfor %}
      {% if latest %}
      {% set vv=[latest.v0,latest.v1,latest.v2,latest.v3] %}
      {% for i,d in [(0,'N'),(1,'S'),(2,'E'),(3,'W')] %}
      <div class="car {{d}}" style="opacity:{% if vv[i] %}1{% else %}0.08{% endif %}">🚗</div>
      {% endfor %}
      {% endif %}
    </div>
  </div>

  <div class="cards">
    {% set ln=['North','South','East','West'] %}
    {% for i in range(4) %}
    {% set ig = latest and latest.green==i %}
    <div class="card {% if ig %}green{% endif %}">
      <div class="card-head">
        <h3>Lane {{i+1}} · {{ln[i]}}</h3>
        <span class="badge {% if ig %}g{% else %}r{% endif %}">{% if ig %}GREEN{% else %}RED{% endif %}</span>
      </div>
      <div class="tl-mini">
        <div class="bm br {% if not ig %}lit{% endif %}"></div>
        <div class="bm by"></div>
        <div class="bm bg {% if ig %}lit{% endif %}"></div>
      </div>
      {% if latest %}
      {% set vd=[latest.v0,latest.v1,latest.v2,latest.v3] %}
      {% set dd=[latest.d0,latest.d1,latest.d2,latest.d3] %}
      {% set td=[latest.t0,latest.t1,latest.t2,latest.t3] %}
      <div class="row">Vehicle <span class="{% if vd[i] %}g{% else %}r{% endif %}">{% if vd[i] %}✅ Yes{% else %}❌ No{% endif %}</span></div>
      <div class="row">Distance <span>{{dd[i]|round|int}} cm</span></div>
      <div class="row">AI green <span class="g">{{td[i]//1000}}s</span></div>
      {% endif %}
    </div>
    {% endfor %}
  </div>
</div>

<!-- charts -->
<div class="charts">

  <!-- Chart 1: Vehicle count over time -->
  <div class="chart-card">
    <h3>Vehicle detections per cycle</h3>
    <canvas id="c1"></canvas>
  </div>

  <!-- Chart 2: AI green time per lane (latest) -->
  <div class="chart-card">
    <h3>AI-assigned green times (latest cycle)</h3>
    <canvas id="c2"></canvas>
  </div>

  <!-- Chart 3: Per-lane vehicle history (wide) -->
  <div class="chart-card chart-wide">
    <h3>Per-lane traffic density — last 30 cycles</h3>
    <canvas id="c3" style="max-height:160px"></canvas>
  </div>

  <!-- Chart 4: Distance readings -->
  <div class="chart-card">
    <h3>Sensor distance readings (cm)</h3>
    <canvas id="c4"></canvas>
  </div>

  <!-- Chart 5: Green time trend per lane -->
  <div class="chart-card">
    <h3>AI green time trend per lane</h3>
    <canvas id="c5"></canvas>
  </div>

</div>

<!-- AI decision log -->
<div class="log-card">
  <h2>AI Decision Log <span class="chip">Claude claude-sonnet-4-20250514</span></h2>
  {% if logs %}
  <table>
    <tr><th>Time</th><th>Src</th><th>Green</th><th>Vehicles</th><th>Times (s)</th><th>AI Reasoning</th></tr>
    {% for r in logs %}
    <tr>
      <td>{{r.ts[11:]}}</td>
      <td>{% if r.source=='SIM' %}<span class="ssim">◉ SIM</span>{% else %}<span class="shw">◉ HW</span>{% endif %}</td>
      <td>L{{r.green+1}} {{ln[r.green]}}</td>
      <td>{% for j in range(4) %}{% if [r.v0,r.v1,r.v2,r.v3][j] %}L{{j+1}} {% endif %}{% endfor %}</td>
      <td class="tg">{{r.t0//1000}}/{{r.t1//1000}}/{{r.t2//1000}}/{{r.t3//1000}}</td>
      <td class="ai">{{r.reason}}</td>
    </tr>
    {% endfor %}
  </table>
  {% else %}
  <p style="text-align:center;color:var(--muted);padding:32px">⏳ Starting simulation — data populates shortly...</p>
  {% endif %}
</div>

<script>
const CD = {{ chart_data | tojson }};
const C  = Chart;
const COLORS = ['#38bdf8','#22c55e','#f59e0b','#a78bfa'];
const NAMES  = ['North','South','East','West'];

const base = {
  responsive:true, maintainAspectRatio:true,
  plugins:{legend:{labels:{color:'#94a3b8',font:{size:11}}}},
  scales:{
    x:{ticks:{color:'#4a6080',font:{size:10},maxTicksLimit:8},grid:{color:'#0f2040'}},
    y:{ticks:{color:'#4a6080',font:{size:10}},grid:{color:'#0f2040'}}
  }
};

/* chart 1 — total vehicles per cycle */
new C(document.getElementById('c1'), {
  type:'line',
  data:{
    labels: CD.labels,
    datasets:[{
      label:'Vehicles detected',
      data: CD.v_totals,
      borderColor:'#38bdf8', backgroundColor:'rgba(56,189,248,.08)',
      fill:true, tension:.4, pointRadius:3, pointBackgroundColor:'#38bdf8'
    }]
  },
  options:{...base}
});

/* chart 2 — bar: AI green time latest cycle */
const lastT = CD.t_lanes.length ? CD.t_lanes[CD.t_lanes.length-1] : [5,5,5,5];
new C(document.getElementById('c2'), {
  type:'bar',
  data:{
    labels: NAMES,
    datasets:[{
      label:'Green time (s)',
      data: lastT,
      backgroundColor: COLORS.map(c=>c+'99'),
      borderColor: COLORS, borderWidth:1.5, borderRadius:6
    }]
  },
  options:{
    ...base,
    plugins:{...base.plugins,legend:{display:false}},
    scales:{...base.scales, y:{...base.scales.y, min:0, max:12}}
  }
});

/* chart 3 — per-lane vehicle detection lines */
new C(document.getElementById('c3'), {
  type:'line',
  data:{
    labels: CD.labels,
    datasets: NAMES.map((n,i)=>({
      label: n,
      data: CD.vl[i],
      borderColor: COLORS[i], backgroundColor: COLORS[i]+'18',
      fill:false, tension:.3, pointRadius:2,
      borderWidth:2
    }))
  },
  options:{
    ...base,
    scales:{
      x:{...base.scales.x},
      y:{...base.scales.y, min:0, max:1.2, ticks:{...base.scales.y.ticks, stepSize:1}}
    }
  }
});

/* chart 4 — distance readings scatter */
new C(document.getElementById('c4'), {
  type:'line',
  data:{
    labels: CD.labels,
    datasets: NAMES.map((n,i)=>({
      label: n,
      data: CD.dl[i],
      borderColor: COLORS[i],
      fill:false, tension:.35, pointRadius:2, borderWidth:1.5
    }))
  },
  options:{...base}
});

/* chart 5 — green time trend per lane */
new C(document.getElementById('c5'), {
  type:'line',
  data:{
    labels: CD.labels,
    datasets: NAMES.map((n,i)=>({
      label: n,
      data: CD.t_lanes.map(t=>t[i]),
      borderColor: COLORS[i], backgroundColor: COLORS[i]+'15',
      fill:true, tension:.4, pointRadius:2, borderWidth:2
    }))
  },
  options:{...base}
});
</script>
</body></html>"""

# ── routes ───────────────────────────────────────────────────
@app.route("/")
def index():
    # one sim cycle per page load (serverless-safe)
    try:
        sim_cycle()
    except Exception as e:
        print("sim err:", e)
    logs = db_logs(25)
    # rename fields to match template
    for r in logs:
        r["green"] = r.pop("green_lane", r.get("green", 0))
        r["v0"] = r.pop("v0", r.get("v0", 0)) if "v0" in r else r.get("lane0_vehicle", 0)
    logs2 = db_logs(25)
    return render_template_string(PAGE,
        logs       = logs2,
        stats      = db_stats(),
        chart_data = db_chart_data(),
        apikey     = bool(APIKEY),
        sim        = True
    )

@app.route("/data", methods=["POST"])
def data():
    d = request.json or {}
    density  = d.get("density",      [0,0,0,0])
    dist     = d.get("distance",     [400.0]*4)
    cur      = d.get("currentGreen", 0)
    times, reason = ai_decide(density, dist, cur)
    db_save(density, dist, cur, times, reason, "ESP32")
    return jsonify({"greenTime": times})

@app.route("/api/stats")
def stats_route():
    return jsonify(db_stats())

@app.route("/api/logs")
def logs_route():
    return jsonify(db_logs(50))

# ── init & run ───────────────────────────────────────────────
init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print("Dashboard → http://localhost:{}".format(port))
    print("API key  :", "SET ✅" if APIKEY else "NOT SET ⚠️  (rule-based fallback)")
    app.run(host="0.0.0.0", port=port, debug=True)
