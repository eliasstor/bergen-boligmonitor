/* Bergen Boligmonitor — interaktivt dashboard (støtter både FastAPI og statisk HTML-rapport) */

const PALETTE = {
  fjord: "#1a5b75",
  fjordLight: "rgba(26, 91, 117, 0.16)",
  terracotta: "#c25934",
  terracottaLight: "rgba(194, 89, 52, 0.18)",
  spruce: "#236e52",
  spruceLight: "rgba(35, 110, 82, 0.16)",
  ochre: "#b88225",
  slate: "#5c707c",
  plum: "#6d4c6b",
  grid: "#e6ebe5",
};

let APP_DATA = null;
const CHARTS = {};

function fmtNum(val, decimals = 0) {
  if (val === null || val === undefined || Number.isNaN(val)) return "–";
  return Number(val).toLocaleString("nb-NO", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function fmtKr(val) {
  if (val === null || val === undefined || Number.isNaN(val)) return "–";
  return `${fmtNum(Math.round(val))} kr`;
}

function fmtDateShort(iso) {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleString("nb-NO", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showBanner(msg, isError = false) {
  const el = document.getElementById("status-banner");
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
}

function hideBanner() {
  document.getElementById("status-banner").classList.add("hidden");
}

function makeChart(canvasId, config) {
  if (typeof Chart === "undefined") {
    const el = document.getElementById(canvasId);
    if (el && el.parentElement) {
      el.parentElement.innerHTML =
        '<p class="muted" style="padding:24px 0;">Chart.js kunne ikke lastes (offline). Tabellene under viser alle tall.</p>';
    }
    return;
  }
  if (CHARTS[canvasId]) {
    CHARTS[canvasId].destroy();
  }
  const ctx = document.getElementById(canvasId);
  if (!ctx) return;
  CHARTS[canvasId] = new Chart(ctx, config);
}

function baseChartOptions(yCallback) {
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: {
        position: "bottom",
        labels: {
          usePointStyle: true,
          boxWidth: 8,
          padding: 16,
          font: { family: "Plus Jakarta Sans, sans-serif", size: 12 },
          color: "#4d606c",
        },
      },
      tooltip: {
        backgroundColor: "#13232e",
        titleFont: { family: "Plus Jakarta Sans, sans-serif", size: 12.5, weight: "600" },
        bodyFont: { family: "JetBrains Mono, monospace", size: 12 },
        padding: 10,
        cornerRadius: 8,
      },
    },
    scales: {
      x: {
        grid: { display: false },
        ticks: { color: "#6c7d87", font: { size: 11.5 } },
      },
      y: {
        grid: { color: PALETTE.grid },
        ticks: {
          color: "#6c7d87",
          font: { family: "JetBrains Mono, monospace", size: 11 },
          callback: yCallback || ((v) => fmtNum(v)),
        },
      },
    },
  };
}

function kpiCardHtml({ label, value, sub, delta, deltaGoodWhenDown = false }) {
  let deltaHtml = "";
  if (delta !== null && delta !== undefined) {
    const sign = delta > 0 ? "+" : "";
    let cls = "neutral";
    if (delta > 0) cls = deltaGoodWhenDown ? "up" : "down";
    if (delta < 0) cls = deltaGoodWhenDown ? "down" : "up";
    deltaHtml = `<span class="kpi-delta ${cls}">${sign}${fmtNum(delta, Number.isInteger(delta) ? 0 : 1)}</span>`;
  }
  return `
    <div class="kpi-card">
      <div class="kpi-label">${escapeHtml(label)}</div>
      <div class="kpi-value">${escapeHtml(value)}</div>
      <div class="kpi-sub">${deltaHtml}${escapeHtml(sub || "")}</div>
    </div>
  `;
}

function renderOverview(data) {
  const m = data.market;
  const ssb = data.ssb.latest_kpis;

  const kpis = [
    {
      label: "Aktive leieboliger",
      value: fmtNum(m.active_listings),
      sub: `Finn: ${fmtNum(m.by_source.finn?.count || 0)} · Hybel: ${fmtNum(m.by_source.hybel?.count || 0)}`,
    },
    {
      label: "Median leie (hele boliger)",
      value: fmtKr(m.median_price_whole),
      sub: `Snitt ${fmtKr(m.avg_price_whole)} · ${fmtNum(m.whole_listings)} boliger`,
    },
    {
      label: "Median leie per m²",
      value: m.median_price_per_sqm ? `${fmtNum(m.median_price_per_sqm, 0)} kr/m²` : "–",
      sub: m.avg_sqm_whole ? `Snittareal ${fmtNum(m.avg_sqm_whole, 0)} m²` : "Ingen arealdata",
    },
    {
      label: "Kommunal boligkø (nye)",
      value: ssb.venteliste_nye ? fmtNum(ssb.venteliste_nye.value) : "–",
      delta: ssb.venteliste_nye?.delta,
      deltaGoodWhenDown: true,
      sub: ssb.venteliste_nye ? `per 31.12.${ssb.venteliste_nye.year} (SSB 13142)` : "SSB ikke hentet",
    },
    {
      label: "Kommunale utleieboliger",
      value: ssb.kommunale_boliger_totalt ? fmtNum(ssb.kommunale_boliger_totalt.value) : "–",
      delta: ssb.kommunale_boliger_totalt?.delta,
      deltaGoodWhenDown: false,
      sub: ssb.kommunale_boliger_per_1000
        ? `${fmtNum(ssb.kommunale_boliger_per_1000.value, 1)} per 1 000 innb. (${ssb.kommunale_boliger_totalt.year})`
        : "",
    },
    {
      label: "Midlertidige botilbud",
      value: ssb.midlertidig_botilbud ? fmtNum(ssb.midlertidig_botilbud.value) : "–",
      delta: ssb.midlertidig_botilbud?.delta,
      deltaGoodWhenDown: true,
      sub: ssb.midlertidig_over_3mnd
        ? `herav ${fmtNum(ssb.midlertidig_over_3mnd.value)} over 3 mnd (${ssb.midlertidig_botilbud.year})`
        : "",
    },
  ];
  document.getElementById("overview-kpis").innerHTML = kpis.map(kpiCardHtml).join("");

  // Chart 1: Bydelspriser
  const districtsForChart = m.by_district
    .filter((d) => d.median_price && d.count >= 2)
    .sort((a, b) => (b.median_price || 0) - (a.median_price || 0));

  makeChart("chart-district-price", {
    type: "bar",
    data: {
      labels: districtsForChart.map((d) => `${d.district} (${d.count})`),
      datasets: [
        {
          label: "Median månedsleie (kr)",
          data: districtsForChart.map((d) => d.median_price),
          backgroundColor: PALETTE.fjord,
          borderRadius: 6,
          barThickness: 20,
        },
      ],
    },
    options: {
      ...baseChartOptions((v) => `${fmtNum(v)} kr`),
      indexAxis: "y",
      plugins: { ...baseChartOptions().plugins, legend: { display: false } },
      scales: {
        x: {
          grid: { color: PALETTE.grid },
          ticks: {
            color: "#6c7d87",
            font: { family: "JetBrains Mono, monospace", size: 11 },
            callback: (v) => `${fmtNum(v)}`,
          },
        },
        y: { grid: { display: false }, ticks: { color: "#13232e", font: { size: 12, weight: "500" } } },
      },
    },
  });

  // Chart 2: Prisdistribusjon
  makeChart("chart-price-dist", {
    type: "bar",
    data: {
      labels: m.price_histogram.map((b) => b.label),
      datasets: [
        {
          label: "Hele boliger",
          data: m.price_histogram.map((b) => b.whole_count),
          backgroundColor: PALETTE.fjord,
          borderRadius: 4,
        },
        {
          label: "Rom / bofellesskap",
          data: m.price_histogram.map((b) => b.shared_count),
          backgroundColor: PALETTE.ochre,
          borderRadius: 4,
        },
      ],
    },
    options: {
      ...baseChartOptions(),
      scales: {
        x: { stacked: true, grid: { display: false }, ticks: { color: "#6c7d87", font: { size: 11 } } },
        y: { stacked: true, grid: { color: PALETTE.grid }, ticks: { color: "#6c7d87", precision: 0 } },
      },
    },
  });

  // Chart 3: KOSTRA oversikt
  const k = data.ssb.kostra;
  makeChart("chart-overview-kostra", {
    type: "line",
    data: {
      labels: k.years,
      datasets: [
        {
          label: "Søknader om kommunal bolig",
          data: k.soknader_totalt,
          borderColor: PALETTE.fjord,
          backgroundColor: PALETTE.fjordLight,
          tension: 0.25,
          fill: false,
          borderWidth: 2.2,
        },
        {
          label: "Tildelte boliger",
          data: k.tildelinger_totalt,
          borderColor: PALETTE.spruce,
          tension: 0.25,
          borderWidth: 2.2,
        },
        {
          label: "Nye på venteliste (boligkø)",
          data: k.venteliste_nye,
          borderColor: PALETTE.terracotta,
          backgroundColor: PALETTE.terracottaLight,
          tension: 0.25,
          borderWidth: 2.4,
        },
      ],
    },
    options: baseChartOptions(),
  });

  // Segmenttabell
  const segBody = document.querySelector("#table-segments tbody");
  segBody.innerHTML = m.by_segment
    .map(
      (s) => `
      <tr>
        <td><strong>${escapeHtml(s.segment)}</strong></td>
        <td class="num">${fmtNum(s.count)}</td>
        <td class="num">${fmtKr(s.median_price)}</td>
        <td class="num">${fmtKr(s.avg_price)}</td>
        <td class="num">${s.avg_sqm ? `${fmtNum(s.avg_sqm, 0)} m²` : "–"}</td>
      </tr>`
    )
    .join("");

  // Bydelstabell
  const distBody = document.querySelector("#table-districts tbody");
  distBody.innerHTML = m.by_district
    .map(
      (d) => `
      <tr>
        <td><strong>${escapeHtml(d.district)}</strong></td>
        <td class="num">${fmtNum(d.count)}</td>
        <td class="num">${fmtNum(d.whole_count)}</td>
        <td class="num">${fmtNum(d.shared_count)}</td>
        <td class="num">${fmtKr(d.median_price)}</td>
        <td class="num">${fmtKr(d.avg_price)}</td>
        <td class="num">${d.median_price_per_sqm ? `${fmtNum(d.median_price_per_sqm, 0)} kr` : "–"}</td>
        <td class="num">${d.avg_sqm ? `${fmtNum(d.avg_sqm, 0)} m²` : "–"}</td>
      </tr>`
    )
    .join("");
}

function populateDistrictFilter(listings) {
  const select = document.getElementById("f-district");
  const current = select.value;
  const districts = [...new Set(listings.map((l) => l.district).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, "nb")
  );
  select.innerHTML =
    '<option value="">Alle bydeler</option>' +
    districts.map((d) => `<option value="${escapeHtml(d)}">${escapeHtml(d)}</option>`).join("");
  select.value = current;
}

function renderListingsTable() {
  if (!APP_DATA) return;
  const search = document.getElementById("f-search").value.trim().toLowerCase();
  const district = document.getElementById("f-district").value;
  const source = document.getElementById("f-source").value;
  const maxPrice = Number(document.getElementById("f-max-price").value) || null;
  const minBed = document.getElementById("f-min-bed").value !== "" ? Number(document.getElementById("f-min-bed").value) : null;
  const excludeShared = document.getElementById("f-exclude-shared").checked;
  const onlyNew = document.getElementById("f-only-new").checked;
  const sort = document.getElementById("f-sort").value;

  const cutoff24h = new Date(Date.now() - 24 * 3600 * 1000).toISOString();

  let items = APP_DATA.listings.filter((l) => {
    if (district && l.district !== district) return false;
    if (source && l.source !== source) return false;
    if (maxPrice && (!l.price_nok || l.price_nok > maxPrice)) return false;
    if (minBed !== null && (l.bedrooms === null || l.bedrooms === undefined || l.bedrooms < minBed)) return false;
    if (excludeShared && l.is_shared) return false;
    if (onlyNew && (l.first_seen_at || "") < cutoff24h) return false;
    if (search) {
      const hay = `${l.title || ""} ${l.address || ""} ${l.district || ""} ${l.landlord || ""}`.toLowerCase();
      if (!hay.includes(search)) return false;
    }
    return true;
  });

  items = [...items].sort((a, b) => {
    if (sort === "price_asc") return (a.price_nok ?? 1e9) - (b.price_nok ?? 1e9);
    if (sort === "price_desc") return (b.price_nok ?? -1) - (a.price_nok ?? -1);
    if (sort === "ppsqm_asc") return (a.price_per_sqm ?? 1e9) - (b.price_per_sqm ?? 1e9);
    if (sort === "sqm_desc") return (b.sqm ?? -1) - (a.sqm ?? -1);
    return String(b.first_seen_at || "").localeCompare(String(a.first_seen_at || ""));
  });

  document.getElementById("listings-count-label").textContent = `Viser ${fmtNum(items.length)} av ${fmtNum(APP_DATA.listings.length)} aktive annonser`;

  const tbody = document.querySelector("#table-listings tbody");
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="muted" style="text-align:center;padding:28px;">Ingen annonser passer filtrene dine.</td></tr>';
    return;
  }

  tbody.innerHTML = items
    .slice(0, 250)
    .map((l) => {
      const isNew = (l.first_seen_at || "") >= cutoff24h;
      const drop = l.price_change_nok && l.price_change_nok < 0;
      const srcBadge =
        l.source === "finn"
          ? '<span class="badge badge-finn">Finn.no</span>'
          : '<span class="badge badge-hybel">Hybel.no</span>';
      const typeMeta = [l.property_type, l.bedrooms !== null && l.bedrooms !== undefined ? `${l.bedrooms} sov` : null]
        .filter(Boolean)
        .join(" · ");
      return `
        <tr>
          <td>
            <a class="listing-title-link" href="${escapeHtml(l.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(l.title)}</a>
            ${isNew ? '<span class="badge badge-new">Ny</span>' : ""}
            ${drop ? `<span class="badge badge-drop">${fmtKr(l.price_change_nok)}</span>` : ""}
            <div class="listing-addr">${escapeHtml(l.address || "Bergen")}${l.landlord ? ` · ${escapeHtml(l.landlord)}` : ""}</div>
          </td>
          <td>${escapeHtml(l.district)}</td>
          <td>${escapeHtml(typeMeta || "–")}</td>
          <td class="num"><strong>${fmtKr(l.price_nok)}</strong></td>
          <td class="num">${l.sqm ? `${fmtNum(l.sqm)} m²` : "–"}</td>
          <td class="num">${l.price_per_sqm ? `${fmtNum(l.price_per_sqm, 0)} kr` : "–"}</td>
          <td>${srcBadge}</td>
          <td class="num">${escapeHtml(fmtDateShort(l.first_seen_at))}</td>
        </tr>
      `;
    })
    .join("");
}

function renderDailyHistory(history) {
  makeChart("chart-daily-history", {
    type: "line",
    data: {
      labels: history.map((h) => h.stat_date),
      datasets: [
        {
          label: "Median månedsleie (kr)",
          data: history.map((h) => h.median_price),
          borderColor: PALETTE.fjord,
          backgroundColor: PALETTE.fjordLight,
          yAxisID: "y",
          tension: 0.25,
          borderWidth: 2.2,
        },
        {
          label: "Aktive annonser",
          data: history.map((h) => h.active_listings),
          borderColor: PALETTE.spruce,
          yAxisID: "y1",
          tension: 0.25,
          borderWidth: 2,
          borderDash: [4, 4],
        },
      ],
    },
    options: {
      ...baseChartOptions((v) => `${fmtNum(v)} kr`),
      scales: {
        x: { grid: { display: false }, ticks: { color: "#6c7d87" } },
        y: {
          position: "left",
          grid: { color: PALETTE.grid },
          ticks: { color: PALETTE.fjord, callback: (v) => `${fmtNum(v)} kr` },
        },
        y1: {
          position: "right",
          grid: { display: false },
          ticks: { color: PALETTE.spruce, precision: 0 },
        },
      },
    },
  });
}

function renderMunicipal(data) {
  const kpi = data.ssb.latest_kpis;
  const k = data.ssb.kostra;
  const h = data.ssb.husbanken;
  const b = data.ssb.bostedslose || null;
  const storbyMidl = data.ssb.midlertidig_storby || [];

  const cards = [
    {
      label: "Bostedsløse i Bergen",
      value: b ? fmtNum(b.bergen_latest) : "–",
      delta: b ? b.bergen_change_abs : null,
      deltaGoodWhenDown: true,
      sub: b
        ? `${fmtNum(b.bergen_per_1000, 2)} per 1 000 innb. (${b.latest_year}, +${fmtNum(b.bergen_change_pct, 1)} % fra 2020)`
        : "",
    },
    {
      label: "Midlertidig botilbud",
      value: kpi.midlertidig_botilbud ? fmtNum(kpi.midlertidig_botilbud.value) : "–",
      delta: kpi.midlertidig_botilbud?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.midlertidig_over_3mnd_pct
        ? `${fmtNum(kpi.midlertidig_over_3mnd_pct.value, 0)} % over 3 mnd · ${fmtNum(kpi.midlertidig_med_barn?.value)} med barn (${kpi.midlertidig_botilbud.year})`
        : "",
    },
    {
      label: "Venteliste (nye i kø)",
      value: kpi.venteliste_nye ? fmtNum(kpi.venteliste_nye.value) : "–",
      delta: kpi.venteliste_nye?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.venteliste_nye ? `husstander i ${kpi.venteliste_nye.year} (SSB 13142)` : "",
    },
    {
      label: "Søknader kommunal bolig",
      value: kpi.soknader_totalt ? fmtNum(kpi.soknader_totalt.value) : "–",
      delta: kpi.soknader_totalt?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.avslagsprosent ? `Avslagsandel: ${fmtNum(kpi.avslagsprosent.value, 1)} %` : "",
    },
    {
      label: "Kommunale boliger i alt",
      value: kpi.kommunale_boliger_totalt ? fmtNum(kpi.kommunale_boliger_totalt.value) : "–",
      delta: kpi.kommunale_boliger_totalt?.delta,
      deltaGoodWhenDown: false,
      sub: kpi.kommunale_boliger_per_1000
        ? `${fmtNum(kpi.kommunale_boliger_per_1000.value, 1)} per 1 000 innb. · ${fmtNum(kpi.tildelinger?.value)} tildelt`
        : "",
    },
    {
      label: "Statlig bostøtte (Husbanken)",
      value: kpi.bostotte_husstander ? fmtNum(kpi.bostotte_husstander.value) : "–",
      delta: kpi.bostotte_husstander?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.bostotte_kr_mnd
        ? `Snitt ${fmtKr(kpi.bostotte_kr_mnd.value)}/mnd (${kpi.bostotte_husstander.year})`
        : "",
    },
  ];
  document.getElementById("municipal-kpis").innerHTML = cards.map(kpiCardHtml).join("");

  // --- BOSTEDSLØSE I BERGEN (NIBR / OsloMet & Husbanken) ---
  if (b) {
    const homelessKpis = [
      {
        label: "Registrerte bostedsløse (Bergen)",
        value: fmtNum(b.bergen_latest),
        delta: b.bergen_change_abs,
        deltaGoodWhenDown: true,
        sub: `voksne i uke 48 (${b.latest_year}), opp fra ${fmtNum(b.bergen_prev_2020)} i 2020`,
      },
      {
        label: "Andel per 1 000 innb. (Bergen)",
        value: fmtNum(b.bergen_per_1000, 2),
        sub: `Høyest i Norge · landssnitt er ${fmtNum(b.norway_per_1000, 2)} per 1 000`,
      },
      {
        label: "Bostedsløse i Norge totalt",
        value: fmtNum(b.norway_latest),
        delta: b.norway_latest - b.norway_prev_2020,
        deltaGoodWhenDown: true,
        sub: `+${fmtNum(b.norway_change_pct, 1)} % siden 2020 (${b.norway_men_pct} % menn, ${b.norway_women_pct} % kvinner)`,
      },
      {
        label: "Bostedsløse barn (nasjonalt)",
        value: fmtNum(b.norway_children_2025),
        delta: b.norway_children_2025 - b.norway_children_2020,
        deltaGoodWhenDown: true,
        sub: `${fmtNum(b.norway_adults_with_children_2025)} voksne med barn · opp fra ${fmtNum(b.norway_children_2020)} i 2020`,
      },
    ];
    const hkEl = document.getElementById("homeless-kpis");
    if (hkEl) hkEl.innerHTML = homelessKpis.map(kpiCardHtml).join("");

    // Graf: Utvikling bostedsløse Bergen vs. Norge (1996–2025)
    makeChart("chart-homeless-trend", {
      type: "bar",
      data: {
        labels: (b.timeline || []).map((t) => String(t.year)),
        datasets: [
          {
            label: "Bergen (antall voksne)",
            data: (b.timeline || []).map((t) => t.bergen),
            backgroundColor: PALETTE.terracotta,
            borderRadius: 5,
            yAxisID: "y",
          },
          {
            type: "line",
            label: "Norge totalt (høyre akse)",
            data: (b.timeline || []).map((t) => t.norway),
            borderColor: PALETTE.fjord,
            backgroundColor: PALETTE.fjordLight,
            borderWidth: 2.5,
            tension: 0.2,
            pointRadius: 4,
            yAxisID: "y1",
          },
        ],
      },
      options: {
        ...baseChartOptions(),
        scales: {
          x: { grid: { display: false }, ticks: { color: "#6c7d87" } },
          y: {
            position: "left",
            beginAtZero: true,
            grid: { color: PALETTE.grid },
            ticks: { color: PALETTE.terracotta },
          },
          y1: {
            position: "right",
            beginAtZero: true,
            grid: { display: false },
            ticks: { color: PALETTE.fjord },
          },
        },
      },
    });

    // Graf: Storby-sammenligning per 1 000 innbyggere (2025)
    const hCities = b.storbyer || [];
    makeChart("chart-homeless-cities", {
      type: "bar",
      data: {
        labels: hCities.map((c) => c.city),
        datasets: [
          {
            label: "Bostedsløse per 1 000 innbyggere (2025)",
            data: hCities.map((c) => c.per_1000_2025),
            backgroundColor: hCities.map((c) =>
              c.region_code === "4601" ? PALETTE.terracotta : PALETTE.fjord
            ),
            borderRadius: 5,
          },
        ],
      },
      options: {
        ...baseChartOptions((v) => fmtNum(v, 2)),
        plugins: {
          legend: { display: false },
          tooltip: {
            ...baseChartOptions().plugins.tooltip,
            callbacks: {
              label: (ctx) => {
                const c = hCities[ctx.dataIndex];
                return `${fmtNum(c.per_1000_2025, 2)} per 1 000 innb. (${fmtNum(c.count_2025)} personer)`;
              },
            },
          },
        },
      },
    });

    // Tabell: Storbyer 2020 vs 2025
    const hcBody = document.querySelector("#table-homeless-cities tbody");
    if (hcBody) {
      hcBody.innerHTML = hCities
        .map(
          (c) => `
          <tr class="${c.region_code === "4601" ? "row-highlight" : ""}">
            <td><strong>${escapeHtml(c.city)}</strong></td>
            <td class="num">${fmtNum(c.count_2020)}</td>
            <td class="num">${fmtNum(c.count_2025)}</td>
            <td class="num">${c.change_abs >= 0 ? "+" : ""}${fmtNum(c.change_abs)}</td>
            <td class="num">${c.change_pct >= 0 ? "+" : ""}${fmtNum(c.change_pct, 1)} %</td>
            <td class="num">${fmtNum(c.per_1000_2025, 2)}</td>
          </tr>`
        )
        .join("");
    }

    // Faktakort om bostedsløshet i Bergen
    const hfEl = document.getElementById("homeless-facts");
    if (hfEl) {
      const links = b.links || {};
      hfEl.innerHTML = `
        <div class="info-card">
          <strong>Hvem regnes som bostedsløs?</strong>
          Personer uten egen eid eller leid bolig som sover ute, bor i midlertidige botilbud/hospits/natthjem, bor midlertidig hos venner/familie, eller skal løslates fra fengsel/institusjon innen 2 måneder uten bolig.
        </div>
        <div class="info-card">
          <strong>Situasjonen i Bergen (uke 48)</strong>
          Bergen kommune kartlegger årlig i uke 48 (Boligkontoret, NAV, psykisk helse og MO-senteret Gyldenpris). Antallet har økt siden 2021, og Bergen skiller seg også ut med mange eldre langtidsbostedsløse.
          <a href="${escapeHtml(links.bergen_kommune_bostedslose || "#")}" target="_blank" rel="noopener">Se Bergen i tall →</a>
        </div>
        <div class="info-card">
          <strong>Aldersskifte og barnefamilier</strong>
          Nasjonalt er bare ${fmtNum(b.norway_under_25_pct_2025)} % av bostedsløse under 25 år (ned fra 25 % i 2008), og for første gang er flere over 54 år enn under 25. Samtidig økte antall bostedsløse barn kraftig til ${fmtNum(b.norway_children_2025)}.
          <a href="${escapeHtml(links.oslomet_nibr || "#")}" target="_blank" rel="noopener">Les NIBR/OsloMet →</a>
        </div>
      `;
    }
  }

  // --- MIDLERTIDIGE BOTILBUD OG NATTHJEM (SSB 12015) ---
  const tempKpis = [
    {
      label: "Midlertidige botilbud (i alt)",
      value: kpi.midlertidig_botilbud ? fmtNum(kpi.midlertidig_botilbud.value) : "–",
      delta: kpi.midlertidig_botilbud?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.midlertidig_under_14d
        ? `Herav ${fmtNum(kpi.midlertidig_under_14d.value)} (${fmtNum(kpi.midlertidig_under_14d_pct?.value, 0)} %) ≤ 14 dager`
        : "",
    },
    {
      label: "Langvarig opphold (> 3 mnd)",
      value: kpi.midlertidig_over_3mnd ? fmtNum(kpi.midlertidig_over_3mnd.value) : "–",
      delta: kpi.midlertidig_over_3mnd?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.midlertidig_over_3mnd_pct
        ? `${fmtNum(kpi.midlertidig_over_3mnd_pct.value, 0)} % av alle i Bergen (mot 17 % i Oslo)`
        : "",
    },
    {
      label: "Barnefamilier i midl. botilbud",
      value: kpi.midlertidig_med_barn ? fmtNum(kpi.midlertidig_med_barn.value) : "–",
      delta: kpi.midlertidig_med_barn?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.midlertidig_barn_over_3mnd
        ? `${fmtNum(kpi.midlertidig_barn_over_3mnd.value)} (${fmtNum(kpi.midlertidig_barn_over_3mnd_pct?.value, 0)} %) bodde der > 3 mnd`
        : "",
    },
    {
      label: "Husstander i natthjem",
      value: kpi.natthjem ? fmtNum(kpi.natthjem.value) : "–",
      delta: kpi.natthjem?.delta,
      deltaGoodWhenDown: true,
      sub: kpi.midlertidig_unge
        ? `Unge i midl. botilbud: ${fmtNum(kpi.midlertidig_unge.value)} (${fmtNum(kpi.midlertidig_unge_over_3mnd?.value)} > 3 mnd)`
        : "",
    },
  ];
  const tkEl = document.getElementById("temp-housing-kpis");
  if (tkEl) tkEl.innerHTML = tempKpis.map(kpiCardHtml).join("");

  // Midlertidige botilbud over tid (antall)
  makeChart("chart-temp-housing", {
    type: "line",
    data: {
      labels: k.years,
      datasets: [
        {
          label: "Midlertidige botilbud i alt",
          data: k.midlertidig_totalt,
          borderColor: PALETTE.terracotta,
          backgroundColor: PALETTE.terracottaLight,
          fill: true,
          tension: 0.25,
          borderWidth: 2.4,
        },
        {
          label: "Opphold over 3 måneder",
          data: k.midlertidig_over_3mnd,
          borderColor: PALETTE.fjord,
          tension: 0.25,
          borderWidth: 2.2,
        },
        {
          label: "Natthjem",
          data: k.natthjem,
          borderColor: "#13232e",
          borderDash: [4, 3],
          tension: 0.25,
          borderWidth: 2,
        },
        {
          label: "Korttidsopphold (≤ 14 dager)",
          data: k.midlertidig_under_14d,
          borderColor: PALETTE.spruce,
          tension: 0.25,
          borderWidth: 1.9,
        },
        {
          label: "Husstander med unge",
          data: k.midlertidig_unge,
          borderColor: PALETTE.ochre,
          tension: 0.25,
          borderWidth: 1.9,
        },
        {
          label: "Husstander med barn",
          data: k.midlertidig_barn,
          borderColor: PALETTE.plum,
          tension: 0.25,
          borderWidth: 1.9,
        },
      ],
    },
    options: baseChartOptions(),
  });

  // Varighet i midlertidige botilbud (% andeler)
  makeChart("chart-temp-duration", {
    type: "line",
    data: {
      labels: k.years,
      datasets: [
        {
          label: "Alle: over 3 mnd (%)",
          data: k.midlertidig_over_3mnd_pct,
          borderColor: PALETTE.terracotta,
          backgroundColor: PALETTE.terracottaLight,
          fill: true,
          tension: 0.25,
          borderWidth: 2.4,
        },
        {
          label: "Barnefamilier: over 3 mnd (%)",
          data: k.midlertidig_barn_over_3mnd_pct,
          borderColor: PALETTE.plum,
          tension: 0.25,
          borderWidth: 2.1,
        },
        {
          label: "Unge: over 3 mnd (%)",
          data: k.midlertidig_unge_over_3mnd_pct,
          borderColor: PALETTE.ochre,
          tension: 0.25,
          borderWidth: 2,
        },
        {
          label: "Alle: ≤ 14 dager (%)",
          data: k.midlertidig_under_14d_pct,
          borderColor: PALETTE.spruce,
          borderDash: [4, 3],
          tension: 0.25,
          borderWidth: 2,
        },
      ],
    },
    options: baseChartOptions((v) => `${v}%`),
  });

  // Storby-sammenligning: Midlertidige botilbud (SSB 12015)
  if (storbyMidl.length) {
    const yr = storbyMidl[0].year;
    const tChartTitle = document.getElementById("temp-cities-chart-title");
    const tTableTitle = document.getElementById("temp-cities-table-title");
    if (tChartTitle) tChartTitle.textContent = `Storby-sammenligning (${yr}): Andel med opphold over 3 mnd`;
    if (tTableTitle) tTableTitle.textContent = `Storbyene (${yr}): Midlertidige botilbud og natthjem`;

    makeChart("chart-temp-cities", {
      type: "bar",
      data: {
        labels: storbyMidl.map((c) => c.city),
        datasets: [
          {
            label: "Andel opphold > 3 mnd (%)",
            data: storbyMidl.map((c) => c.over_3mnd_pct),
            backgroundColor: storbyMidl.map((c) =>
              c.region_code === "4601" ? PALETTE.terracotta : PALETTE.fjord
            ),
            borderRadius: 5,
            yAxisID: "y",
          },
          {
            type: "line",
            label: "Midlertidige botilbud per 1 000 innb.",
            data: storbyMidl.map((c) => c.per_1000),
            borderColor: "#13232e",
            borderWidth: 2.3,
            pointRadius: 4,
            tension: 0.2,
            yAxisID: "y1",
          },
        ],
      },
      options: {
        ...baseChartOptions(),
        scales: {
          x: { grid: { display: false }, ticks: { color: "#6c7d87" } },
          y: {
            position: "left",
            beginAtZero: true,
            grid: { color: PALETTE.grid },
            ticks: { color: PALETTE.terracotta, callback: (v) => `${v}%` },
          },
          y1: {
            position: "right",
            beginAtZero: true,
            grid: { display: false },
            ticks: { color: "#13232e" },
          },
        },
      },
    });

    const tcBody = document.querySelector("#table-temp-cities tbody");
    if (tcBody) {
      tcBody.innerHTML = storbyMidl
        .map(
          (c) => `
          <tr class="${c.region_code === "4601" ? "row-highlight" : ""}">
            <td><strong>${escapeHtml(c.city)}</strong></td>
            <td class="num">${fmtNum(c.totalt)}</td>
            <td class="num">${c.per_1000 !== null ? fmtNum(c.per_1000, 2) : "–"}</td>
            <td class="num">${fmtNum(c.over_3mnd)}</td>
            <td class="num">${c.over_3mnd_pct !== null ? `${fmtNum(c.over_3mnd_pct, 0)} %` : "–"}</td>
            <td class="num">${fmtNum(c.barn)}</td>
            <td class="num">${fmtNum(c.natthjem)}</td>
          </tr>`
        )
        .join("");
    }
  }

  const infoEl = document.getElementById("temp-housing-info");
  if (infoEl) {
    const links = b?.links || {};
    infoEl.innerHTML = `
      <strong>Rettigheter og tilbud i Bergen:</strong> Etter <em>sosialtjenesteloven § 27</em> har alle som mangler et sted å sove neste døgn rett på midlertidig botilbud via NAV Bergen (klagerett til Statsforvalteren i Vestland innen 3 uker). Kommunen driver bl.a. midlertidig botilbud i Nyhavnsveien 10 (frem til Møllendalsveien 19 står ferdig) samt døgnbemannede tilbud og akuttovernatting for bostedsløse rusavhengige ved Bakkegaten bo- og omsorgssenter (Frelsesarmeen).
      <a href="${escapeHtml(links.bergen_kommune_midlertidig || "#")}" target="_blank" rel="noopener">Midlertidig botilbud (Bergen kommune) →</a> ·
      <a href="${escapeHtml(links.bergen_kommune_akutt || "#")}" target="_blank" rel="noopener">Akuttovernatting →</a>
    `;
  }

  // Årstabell for midlertidige botilbud i Bergen (SSB 12015)
  const tempYearsBody = document.querySelector("#table-temp-years tbody");
  if (tempYearsBody) {
    tempYearsBody.innerHTML = [...k.years]
      .reverse()
      .map((yr) => {
        const i = k.years.indexOf(yr);
        return `
          <tr>
            <td><strong>${yr}</strong></td>
            <td class="num">${fmtNum(k.midlertidig_totalt[i])}</td>
            <td class="num">${fmtNum(k.midlertidig_under_14d?.[i])}</td>
            <td class="num">${fmtNum(k.midlertidig_over_3mnd[i])}</td>
            <td class="num">${k.midlertidig_over_3mnd_pct?.[i] != null ? `${fmtNum(k.midlertidig_over_3mnd_pct[i], 0)} %` : "–"}</td>
            <td class="num">${fmtNum(k.midlertidig_barn[i])}</td>
            <td class="num">${fmtNum(k.midlertidig_barn_over_3mnd?.[i])}</td>
            <td class="num">${fmtNum(k.midlertidig_unge[i])}</td>
            <td class="num">${fmtNum(k.midlertidig_unge_over_3mnd?.[i])}</td>
            <td class="num">${fmtNum(k.natthjem[i])}</td>
          </tr>
        `;
      })
      .join("");
  }

  // Venteliste fordelt på målgruppe
  makeChart("chart-queue-breakdown", {
    type: "bar",
    data: {
      labels: k.years,
      datasets: [
        {
          label: "Psykiske lidelser / rus",
          data: k.venteliste_psy_rus,
          backgroundColor: PALETTE.terracotta,
          borderRadius: 3,
        },
        {
          label: "Andre problemer",
          data: k.venteliste_andre,
          backgroundColor: PALETTE.fjord,
          borderRadius: 3,
        },
        {
          label: "Flyktninger",
          data: k.venteliste_flyktninger,
          backgroundColor: PALETTE.ochre,
          borderRadius: 3,
        },
        {
          label: "Behov for tilrettelagt bolig",
          data: k.venteliste_tilrettelagt,
          backgroundColor: PALETTE.spruce,
          borderRadius: 3,
        },
        {
          type: "line",
          label: "Nye husstander på venteliste totalt",
          data: k.venteliste_nye,
          borderColor: "#13232e",
          borderWidth: 2.2,
          tension: 0.2,
          pointRadius: 3,
        },
      ],
    },
    options: {
      ...baseChartOptions(),
      scales: {
        x: { stacked: true, grid: { display: false }, ticks: { color: "#6c7d87" } },
        y: { stacked: true, grid: { color: PALETTE.grid }, ticks: { color: "#6c7d87" } },
      },
    },
  });

  // Søknader, tildelinger og avslagsprosent
  makeChart("chart-apps-alloc", {
    type: "bar",
    data: {
      labels: k.years,
      datasets: [
        {
          label: "Søknader i alt",
          data: k.soknader_totalt,
          backgroundColor: PALETTE.fjord,
          borderRadius: 4,
          yAxisID: "y",
        },
        {
          label: "Tildelte boliger",
          data: k.tildelinger_totalt,
          backgroundColor: PALETTE.spruce,
          borderRadius: 4,
          yAxisID: "y",
        },
        {
          type: "line",
          label: "Avslagsprosent (%)",
          data: k.avslag_prosent,
          borderColor: PALETTE.terracotta,
          borderWidth: 2.3,
          tension: 0.25,
          yAxisID: "y1",
        },
      ],
    },
    options: {
      ...baseChartOptions(),
      scales: {
        x: { grid: { display: false }, ticks: { color: "#6c7d87" } },
        y: { position: "left", grid: { color: PALETTE.grid }, ticks: { color: "#6c7d87" } },
        y1: {
          position: "right",
          grid: { display: false },
          min: 0,
          max: 100,
          ticks: { color: PALETTE.terracotta, callback: (v) => `${v}%` },
        },
      },
    },
  });

  // Kommunal boligmasse & Husbanken bostøtte
  const bostotteMap = new Map(h.years.map((y, idx) => [y, h.bostotte_husstander[idx]]));
  const startlanMap = new Map(h.years.map((y, idx) => [y, h.startlan_boliger[idx]]));

  makeChart("chart-stock-husbanken", {
    type: "line",
    data: {
      labels: k.years,
      datasets: [
        {
          label: "Kommunalt disponerte boliger",
          data: k.kommunale_boliger_totalt,
          borderColor: PALETTE.fjord,
          tension: 0.2,
          borderWidth: 2.3,
        },
        {
          label: "Herav kommunalt eide",
          data: k.kommunale_boliger_eide,
          borderColor: PALETTE.slate,
          borderDash: [4, 4],
          tension: 0.2,
          borderWidth: 1.8,
        },
        {
          label: "Husstander med statlig bostøtte",
          data: k.years.map((y) => bostotteMap.get(y) ?? null),
          borderColor: PALETTE.ochre,
          tension: 0.2,
          borderWidth: 2.3,
        },
      ],
    },
    options: baseChartOptions(),
  });

  // Årstabell KOSTRA
  const tbody = document.querySelector("#table-kostra-years tbody");
  tbody.innerHTML = [...k.years]
    .reverse()
    .map((yr) => {
      const i = k.years.indexOf(yr);
      return `
        <tr>
          <td><strong>${yr}</strong></td>
          <td class="num">${fmtNum(k.venteliste_nye[i])}</td>
          <td class="num">${fmtNum(k.soknader_totalt[i])}</td>
          <td class="num">${k.avslag_prosent[i] !== null ? `${fmtNum(k.avslag_prosent[i], 1)} %` : "–"}</td>
          <td class="num">${fmtNum(k.tildelinger_totalt[i])}</td>
          <td class="num">${fmtNum(k.kommunale_boliger_totalt[i])}</td>
          <td class="num">${fmtNum(k.midlertidig_totalt[i])}</td>
          <td class="num">${fmtNum(k.midlertidig_over_3mnd[i])}</td>
          <td class="num">${fmtNum(bostotteMap.get(yr))}</td>
          <td class="num">${fmtNum(startlanMap.get(yr))}</td>
        </tr>
      `;
    })
    .join("");
}

function renderOfficialRent(data) {
  const lmu = data.ssb.leiemarkedsundersokelsen;
  const colors = [PALETTE.spruce, PALETTE.fjord, PALETTE.ochre, PALETTE.terracotta, PALETTE.plum];

  const roomDatasets = Object.entries(lmu.monthly_by_rooms || {}).map(([roomLabel, vals], idx) => ({
    label: roomLabel,
    data: vals,
    borderColor: colors[idx % colors.length],
    tension: 0.25,
    borderWidth: 2.2,
  }));

  makeChart("chart-lmu-rooms", {
    type: "line",
    data: {
      labels: lmu.years || [],
      datasets: roomDatasets,
    },
    options: baseChartOptions((v) => `${fmtNum(v)} kr`),
  });

  const zt = lmu.zone_trend_2roms || { years: [], bergenhus_2roms_50: [], ovrige_2roms_50: [] };
  makeChart("chart-lmu-zones", {
    type: "line",
    data: {
      labels: zt.years,
      datasets: [
        {
          label: "Bergen – Bergenhus (2-roms 50 m²)",
          data: zt.bergenhus_2roms_50,
          borderColor: PALETTE.terracotta,
          backgroundColor: PALETTE.terracottaLight,
          tension: 0.25,
          borderWidth: 2.4,
        },
        {
          label: "Bergen – øvrige bydeler (2-roms 50 m²)",
          data: zt.ovrige_2roms_50,
          borderColor: PALETTE.fjord,
          backgroundColor: PALETTE.fjordLight,
          tension: 0.25,
          borderWidth: 2.4,
        },
      ],
    },
    options: baseChartOptions((v) => `${fmtNum(v)} kr`),
  });

  if (lmu.zone_latest_year) {
    document.getElementById("zone-comp-title").textContent =
      `Prisforskjell (${lmu.zone_latest_year}): Bergenhus vs. øvrige bydeler`;
  }

  const zBody = document.querySelector("#table-zone-comp tbody");
  zBody.innerHTML = (lmu.zone_comparison || [])
    .map(
      (z) => `
      <tr>
        <td><strong>${escapeHtml(z.size_label)}</strong></td>
        <td class="num">${fmtKr(z.bergenhus)}</td>
        <td class="num">${fmtKr(z.ovrige_bydeler)}</td>
        <td class="num">${z.diff_nok !== null ? `+${fmtKr(z.diff_nok)}` : "–"}</td>
      </tr>`
    )
    .join("");

  // Kjøringslogg
  const runBody = document.querySelector("#table-runs tbody");
  runBody.innerHTML = (data.runs || [])
    .map(
      (r) => `
      <tr>
        <td>${escapeHtml(fmtDateShort(r.started_at))}</td>
        <td><span class="badge ${r.status === "ok" ? "badge-ok" : "badge-warn"}">${escapeHtml(r.status)}</span></td>
        <td class="num">${fmtNum(r.finn_count)}</td>
        <td class="num">${fmtNum(r.hybel_count)}</td>
        <td class="num">${fmtNum(r.new_listings)}</td>
        <td class="num">${fmtNum(r.removed_listings)}</td>
        <td class="num">${fmtNum(r.ssb_rows)}</td>
        <td>${escapeHtml(r.notes || "OK")}</td>
      </tr>`
    )
    .join("");
}

const NEWS_CATEGORY_META = {
  leiemarked: { label: "Leiemarked", cls: "badge-cat-leiemarked" },
  kommunal_bolig: { label: "Kommunal bolig & kø", cls: "badge-cat-kommunal" },
  politikk: { label: "Politikk (Bergen)", cls: "badge-cat-politikk" },
  boligmarked: { label: "Boligmarked", cls: "badge-cat-boligmarked" },
};

let ACTIVE_NEWS_CATEGORY = "";
let ACTIVE_MAP_METRIC = "median_price";

function lerpColor(t) {
  const clamped = Math.max(0, Math.min(1, t));
  // #d7e8ee (215, 232, 238) -> #1a5b75 (26, 91, 117)
  const r = Math.round(215 + (26 - 215) * clamped);
  const g = Math.round(232 + (91 - 232) * clamped);
  const b = Math.round(238 + (117 - 238) * clamped);
  return `rgb(${r}, ${g}, ${b})`;
}

function showMapDetail(districtName, row) {
  const nameEl = document.getElementById("map-detail-name");
  const hintEl = document.getElementById("map-detail-hint");
  const statsEl = document.getElementById("map-detail-stats");
  if (!nameEl || !statsEl) return;

  if (!row) {
    nameEl.textContent = districtName || "Alle bydeler i Bergen";
    hintEl.textContent = "Ingen aktive annonser registrert for denne bydelen akkurat nå.";
    statsEl.innerHTML = "";
    return;
  }

  nameEl.textContent = row.district;
  hintEl.textContent = "Klikk på bydelen i kartet for å åpne alle annonsene der.";
  statsEl.innerHTML = `
    <div class="map-stat-box"><span>Aktive boliger</span><strong>${fmtNum(row.count)}</strong></div>
    <div class="map-stat-box"><span>Median leie</span><strong>${fmtKr(row.median_price)}</strong></div>
    <div class="map-stat-box"><span>Median kr/m²</span><strong>${row.median_price_per_sqm ? `${fmtNum(row.median_price_per_sqm, 0)} kr` : "–"}</strong></div>
    <div class="map-stat-box"><span>Snittareal</span><strong>${row.avg_sqm ? `${fmtNum(row.avg_sqm, 0)} m²` : "–"}</strong></div>
  `;
}

function renderBergenMap(data) {
  const svg = document.getElementById("bergen-map-svg");
  if (!svg) return;
  const rows = (data.market?.by_district || []).filter((d) => !d.district.includes("uspesifisert"));
  const byName = new Map(rows.map((r) => [r.district, r]));
  const vals = rows.map((r) => Number(r[ACTIVE_MAP_METRIC])).filter((v) => Number.isFinite(v) && v > 0);
  const minV = vals.length ? Math.min(...vals) : 0;
  const maxV = vals.length ? Math.max(...vals) : 1;

  svg.querySelectorAll(".district-shape").forEach((shape) => {
    const dist = shape.dataset.district;
    const row = byName.get(dist);
    const val = row ? Number(row[ACTIVE_MAP_METRIC]) : null;
    const t = val && maxV > minV ? (val - minV) / (maxV - minV) : 0.25;
    shape.style.fill = val ? lerpColor(t) : "#e5ece9";

    const labelEl = svg.querySelector(`[data-label-for="${dist}"]`);
    if (labelEl) {
      if (!val) {
        labelEl.textContent = "–";
      } else if (ACTIVE_MAP_METRIC === "median_price") {
        labelEl.textContent = `${fmtNum(Math.round(val / 100) / 10, 1)}k`;
      } else if (ACTIVE_MAP_METRIC === "median_price_per_sqm") {
        labelEl.textContent = `${fmtNum(val, 0)} kr/m²`;
      } else {
        labelEl.textContent = `${fmtNum(val)} stk`;
      }
      labelEl.style.fill = t > 0.62 ? "#ffffff" : "#13232e";
    }
    const nameLabel = labelEl?.previousElementSibling;
    if (nameLabel) {
      nameLabel.style.fill = t > 0.62 ? "#ffffff" : "#13232e";
    }
  });

  // Vis Bergenhus eller største bydel som standard i sideboksen
  const defaultRow = byName.get("Bergenhus") || rows[0] || null;
  if (defaultRow) {
    showMapDetail(defaultRow.district, defaultRow);
  }
}

function renderDealsAndDom(data) {
  const deals = data.deals || { days_on_market: {}, price_drops: [], undervalued: [] };
  const dom = deals.days_on_market || {};

  const domEl = document.getElementById("dom-kpis");
  if (domEl) {
    domEl.innerHTML = [
      {
        label: "Snitt liggetid (aktive)",
        value: `${fmtNum(dom.avg_active_days ?? 0, 1)} d`,
        sub: `Median ${fmtNum(dom.median_active_days ?? 0, 1)} dager (vokser for hver dag overvåking kjører)`,
      },
      {
        label: "Snitt liggetid (utleid/fjernet)",
        value: dom.avg_removed_days !== null && dom.avg_removed_days !== undefined ? `${fmtNum(dom.avg_removed_days, 1)} d` : "–",
        sub: dom.removed_count ? `Basert på ${fmtNum(dom.removed_count)} fjernede annonser` : "Bygges opp etter dag 2+",
      },
      {
        label: "Prisdropp registrert",
        value: fmtNum((deals.price_drops || []).length),
        sub: "Aktive boliger satt ned i månedsleie",
      },
      {
        label: "Under bydelsmedian (≥15 %)",
        value: fmtNum((deals.undervalued || []).length),
        sub: "Hele boliger med lavest kr/m² i sin bydel",
      },
    ]
      .map(kpiCardHtml)
      .join("");
  }

  const uvBody = document.querySelector("#table-undervalued tbody");
  if (uvBody) {
    const list = deals.undervalued || [];
    uvBody.innerHTML = list.length
      ? list
          .slice(0, 10)
          .map(
            (u) => `
          <tr>
            <td>
              <a class="listing-title-link" href="${escapeHtml(u.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(u.title)}</a>
              <div class="listing-addr">${u.sqm ? `${fmtNum(u.sqm)} m²` : ""}${u.bedrooms ? ` · ${u.bedrooms} sov` : ""}</div>
            </td>
            <td>${escapeHtml(u.district)}</td>
            <td class="num"><strong>${fmtKr(u.price_nok)}</strong></td>
            <td class="num">${fmtNum(u.price_per_sqm, 0)} kr</td>
            <td class="num"><span class="badge badge-ok">−${fmtNum(u.discount_pct, 0)} %</span></td>
          </tr>`
          )
          .join("")
      : '<tr><td colspan="5" class="muted" style="text-align:center;padding:18px;">Ingen boliger ligger mer enn 15 % under bydelsmedianen nå.</td></tr>';
  }

  const pdBody = document.querySelector("#table-pricedrops tbody");
  if (pdBody) {
    const drops = deals.price_drops || [];
    pdBody.innerHTML = drops.length
      ? drops
          .slice(0, 10)
          .map(
            (p) => `
          <tr>
            <td>
              <a class="listing-title-link" href="${escapeHtml(p.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(p.title)}</a>
            </td>
            <td>${escapeHtml(p.district)}</td>
            <td class="num"><strong>${fmtKr(p.price_nok)}</strong></td>
            <td class="num"><span class="badge badge-drop">${fmtKr(p.price_change_nok)}</span></td>
          </tr>`
          )
          .join("")
      : '<tr><td colspan="4" class="muted" style="text-align:center;padding:18px;">Ingen prisnedsettelser registrert ennå (spores automatisk fra dag til dag).</td></tr>';
  }
}

function renderPoliticalCases(data) {
  const list = document.getElementById("political-cases-list");
  if (!list) return;
  const items = (data.political_cases || []).slice(0, 12);
  if (!items.length) {
    list.innerHTML = '<li class="muted" style="padding:12px 0;">Ingen politiske saker hentet ennå.</li>';
    return;
  }
  list.innerHTML = items
    .map(
      (n) => `
      <li class="news-compact-item">
        <div>
          <span class="badge badge-cat-politikk" style="margin-right:6px;">Bergen kommune</span>
          <a class="listing-title-link" href="${escapeHtml(n.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(n.title)}</a>
        </div>
        <span class="num" style="font-size:12px;color:var(--ink-muted);">${escapeHtml(fmtDateShort(n.published_at))}</span>
      </li>`
    )
    .join("");
}

function renderMacroAndAffordability(data) {
  const kpi = data.ssb.latest_kpis || {};
  const bb = data.ssb.boligbygging || { years: [] };
  const aff = data.ssb.affordability || { years: [], student_monthly_grant_nok: 15169 };
  const m = data.market || {};

  const lastAffIdx = (aff.rent_2roms_pct_alene || []).length - 1;
  const latestRentPct = lastAffIdx >= 0 ? aff.rent_2roms_pct_alene[lastAffIdx] : null;
  const latestAffYear = lastAffIdx >= 0 ? aff.years[lastAffIdx] : null;
  const studentShare =
    m.median_price_shared && aff.student_monthly_grant_nok
      ? Math.round((m.median_price_shared / aff.student_monthly_grant_nok) * 100)
      : null;

  const macroEl = document.getElementById("macro-kpis");
  if (macroEl) {
    macroEl.innerHTML = [
      {
        label: "Fullførte boliger",
        value: kpi.fullforte_boliger ? fmtNum(kpi.fullforte_boliger.value) : "–",
        delta: kpi.fullforte_boliger?.delta,
        deltaGoodWhenDown: false,
        sub: kpi.fullforte_boliger ? `boliger i ${kpi.fullforte_boliger.year} (SSB 05940)` : "",
      },
      {
        label: "Igangsatte boliger",
        value: kpi.igangsatte_boliger ? fmtNum(kpi.igangsatte_boliger.value) : "–",
        delta: kpi.igangsatte_boliger?.delta,
        deltaGoodWhenDown: false,
        sub: kpi.igangsatte_boliger ? `tillatelser i ${kpi.igangsatte_boliger.year} (SSB 05940)` : "",
      },
      {
        label: "Folketilvekst (Bergen)",
        value: kpi.folketilvekst ? fmtNum(kpi.folketilvekst.value) : "–",
        delta: kpi.folketilvekst?.delta,
        deltaGoodWhenDown: true,
        sub: kpi.folkemengde ? `Totalt ${fmtNum(kpi.folkemengde.value)} innb. (${kpi.folkemengde.year})` : "",
      },
      {
        label: "Leie-til-inntekt (alene)",
        value: latestRentPct !== null ? `${fmtNum(latestRentPct, 1)} %` : "–",
        sub: latestAffYear ? `2-roms av median etter skatt (${latestAffYear})` : "",
      },
      {
        label: "Student-indikator",
        value: studentShare !== null ? `${studentShare} %` : "–",
        sub: `Kollektiv (${fmtKr(m.median_price_shared)}) av ~${fmtKr(aff.student_monthly_grant_nok)} studiestøtte`,
      },
    ]
      .map(kpiCardHtml)
      .join("");
  }

  // Chart: Boligbygging vs. folketilvekst
  makeChart("chart-construction-pop", {
    type: "bar",
    data: {
      labels: bb.years || [],
      datasets: [
        {
          label: "Igangsatte boliger",
          data: bb.igangsatte || [],
          backgroundColor: PALETTE.fjord,
          borderRadius: 4,
        },
        {
          label: "Fullførte boliger",
          data: bb.fullforte || [],
          backgroundColor: PALETTE.spruce,
          borderRadius: 4,
        },
        {
          type: "line",
          label: "Folketilvekst (personer)",
          data: bb.folketilvekst || [],
          borderColor: PALETTE.terracotta,
          borderWidth: 2.4,
          tension: 0.25,
        },
      ],
    },
    options: baseChartOptions(),
  });

  // Chart: Leie-til-inntekt %
  makeChart("chart-affordability", {
    type: "line",
    data: {
      labels: aff.years || [],
      datasets: [
        {
          label: "2-roms av medianinntekt (aleneboende)",
          data: aff.rent_2roms_pct_alene || [],
          borderColor: PALETTE.terracotta,
          backgroundColor: PALETTE.terracottaLight,
          fill: true,
          tension: 0.25,
          borderWidth: 2.4,
        },
        {
          label: "1-roms av medianinntekt (aleneboende)",
          data: aff.rent_1roms_pct_alene || [],
          borderColor: PALETTE.fjord,
          tension: 0.25,
          borderWidth: 2.2,
        },
        {
          label: "2-roms av medianinntekt (alle husholdninger)",
          data: aff.rent_2roms_pct_alle || [],
          borderColor: PALETTE.spruce,
          borderDash: [4, 4],
          tension: 0.25,
          borderWidth: 2,
        },
      ],
    },
    options: baseChartOptions((v) => `${v}%`),
  });
}

function renderOverviewNews(news) {
  const list = document.getElementById("overview-news-list");
  if (!list) return;
  const top = (news || []).slice(0, 6);
  if (!top.length) {
    list.innerHTML = '<li class="muted" style="padding:12px 0;">Ingen nyhetssaker hentet ennå.</li>';
    return;
  }
  list.innerHTML = top
    .map((n) => {
      const meta = NEWS_CATEGORY_META[n.category] || { label: "Nyheter", cls: "badge-cat-boligmarked" };
      return `
        <li class="news-compact-item">
          <div>
            <span class="badge ${meta.cls}" style="margin-right:6px;">${escapeHtml(meta.label)}</span>
            <a class="listing-title-link" href="${escapeHtml(n.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(n.title)}</a>
            <span class="listing-addr"> · ${escapeHtml(n.publisher)}</span>
          </div>
          <span class="num" style="font-size:12px;color:var(--ink-muted);">${escapeHtml(fmtDateShort(n.published_at))}</span>
        </li>
      `;
    })
    .join("");
}

function renderNewsFeed() {
  if (!APP_DATA) return;
  const grid = document.getElementById("news-grid");
  if (!grid) return;
  const search = (document.getElementById("f-news-search")?.value || "").trim().toLowerCase();
  const items = (APP_DATA.news || []).filter((n) => {
    if (ACTIVE_NEWS_CATEGORY && n.category !== ACTIVE_NEWS_CATEGORY) return false;
    if (search) {
      const hay = `${n.title || ""} ${n.publisher || ""} ${n.summary || ""}`.toLowerCase();
      if (!hay.includes(search)) return false;
    }
    return true;
  });

  const countEl = document.getElementById("news-count-label");
  if (countEl) {
    countEl.textContent = `Viser ${fmtNum(items.length)} av ${fmtNum((APP_DATA.news || []).length)} relevante nyhetssaker`;
  }

  if (!items.length) {
    grid.innerHTML = '<p class="muted">Ingen nyhetssaker passer filteret.</p>';
    return;
  }

  grid.innerHTML = items
    .map((n) => {
      const meta = NEWS_CATEGORY_META[n.category] || { label: "Nyheter", cls: "badge-cat-boligmarked" };
      return `
        <article class="news-card">
          <div class="news-meta">
            <span class="badge ${meta.cls}">${escapeHtml(meta.label)}</span>
            <span>${escapeHtml(fmtDateShort(n.published_at))}</span>
          </div>
          <h3 class="news-title">
            <a href="${escapeHtml(n.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(n.title)}</a>
          </h3>
          ${n.summary ? `<p class="news-summary">${escapeHtml(n.summary)}</p>` : ""}
          <div class="news-meta" style="margin-top:auto;padding-top:4px;">
            <strong>${escapeHtml(n.publisher)}</strong>
            <a href="${escapeHtml(n.url)}" target="_blank" rel="noopener noreferrer" style="color:var(--fjord);text-decoration:none;font-weight:600;">Les sak ↗</a>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderAll(data) {
  APP_DATA = data;
  document.getElementById("last-updated-label").textContent =
    `Sist oppdatert ${fmtDateShort(data.generated_at)} · ${fmtNum(data.market.active_listings)} aktive annonser`;
  renderOverview(data);
  renderBergenMap(data);
  renderOverviewNews(data.news || []);
  populateDistrictFilter(data.listings || []);
  renderListingsTable();
  renderDealsAndDom(data);
  renderDailyHistory(data.daily_history || []);
  renderMunicipal(data);
  renderPoliticalCases(data);
  renderMacroAndAffordability(data);
  renderOfficialRent(data);
  renderNewsFeed();
}

function downloadBlob(filename, content, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function exportCsvClient() {
  if (!window.__STATIC_MODE__) {
    window.location.href = "/api/export/csv";
    return;
  }
  const cols = [
    "source", "external_id", "title", "address", "district",
    "price_nok", "sqm", "price_per_sqm", "bedrooms", "property_type",
    "landlord", "first_seen_at", "url",
  ];
  const esc = (v) => `"${String(v ?? "").replaceAll('"', '""')}"`;
  const lines = [cols.join(",")];
  for (const row of APP_DATA.listings || []) {
    lines.push(cols.map((c) => esc(row[c])).join(","));
  }
  downloadBlob("bergen_leiemarked.csv", "\ufeff" + lines.join("\n"), "text/csv;charset=utf-8");
}

function exportJsonClient() {
  if (!window.__STATIC_MODE__) {
    window.location.href = "/api/export/json";
    return;
  }
  downloadBlob("bergen_boligmonitor.json", JSON.stringify(APP_DATA, null, 2), "application/json");
}

async function loadData() {
  if (window.__INITIAL_DATA__) {
    renderAll(window.__INITIAL_DATA__);
    document.getElementById("btn-refresh").style.display = "none";
    document.getElementById("footer-mode-note").textContent = "Frittstående HTML-rapport (øyeblikksbilde)";
    return;
  }

  document.getElementById("footer-mode-note").textContent = "Direkte koblet til lokal SQLite-database";
  try {
    const res = await fetch("/api/dashboard");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    renderAll(data);
    hideBanner();
  } catch (err) {
    showBanner(`Kunne ikke laste data fra serveren: ${err.message}`, true);
  }
}

async function triggerRefresh() {
  const btn = document.getElementById("btn-refresh");
  btn.disabled = true;
  btn.textContent = "Henter data …";
  showBanner("Henter ferske leieannonser fra Finn.no og Hybel.no samt SSB-tall for Bergen …");
  try {
    const res = await fetch("/api/collect", { method: "POST" });
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
    showBanner(
      `Oppdatering fullført: ${fmtNum(body.finn_count)} fra Finn.no, ${fmtNum(body.hybel_count)} fra Hybel.no, ${fmtNum(body.new_listings)} nye annonser og ${fmtNum(body.ssb_rows)} SSB-observasjoner.`
    );
    await loadData();
  } catch (err) {
    showBanner(`Feil under oppdatering: ${err.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Oppdater nå";
  }
}

function initInteractions() {
  // Faner
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", String(b === btn));
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `panel-${target}`);
      });
      btn.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    });
  });

  // Filtre
  ["f-search", "f-district", "f-source", "f-max-price", "f-min-bed", "f-sort", "f-exclude-shared", "f-only-new"].forEach(
    (id) => {
      const el = document.getElementById(id);
      if (el) {
        el.addEventListener(el.type === "search" || el.type === "number" ? "input" : "change", renderListingsTable);
      }
    }
  );

  document.getElementById("btn-reset-filters").addEventListener("click", () => {
    document.getElementById("f-search").value = "";
    document.getElementById("f-district").value = "";
    document.getElementById("f-source").value = "";
    document.getElementById("f-max-price").value = "";
    document.getElementById("f-min-bed").value = "";
    document.getElementById("f-sort").value = "newest";
    document.getElementById("f-exclude-shared").checked = false;
    document.getElementById("f-only-new").checked = false;
    renderListingsTable();
  });

  document.getElementById("btn-export-csv").addEventListener("click", exportCsvClient);
  document.getElementById("btn-export-json").addEventListener("click", exportJsonClient);
  document.getElementById("btn-refresh").addEventListener("click", triggerRefresh);

  // Nyhetsfeed-filtre
  document.querySelectorAll("[data-news-cat]").forEach((pill) => {
    pill.addEventListener("click", () => {
      ACTIVE_NEWS_CATEGORY = pill.dataset.newsCat || "";
      document.querySelectorAll("[data-news-cat]").forEach((p) => p.classList.toggle("active", p === pill));
      renderNewsFeed();
    });
  });

  const newsSearch = document.getElementById("f-news-search");
  if (newsSearch) {
    newsSearch.addEventListener("input", renderNewsFeed);
  }

  const seeAllBtn = document.getElementById("btn-see-all-news");
  if (seeAllBtn) {
    seeAllBtn.addEventListener("click", () => {
      document.getElementById("tab-news")?.click();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  }

  // Interaktivt bydelskart: metrikknapper + hover + klikk-for-å-filtrere
  document.querySelectorAll("[data-map-metric]").forEach((pill) => {
    pill.addEventListener("click", () => {
      ACTIVE_MAP_METRIC = pill.dataset.mapMetric || "median_price";
      document.querySelectorAll("[data-map-metric]").forEach((p) => p.classList.toggle("active", p === pill));
      if (APP_DATA) renderBergenMap(APP_DATA);
    });
  });

  document.querySelectorAll("#bergen-map-svg .district-shape").forEach((shape) => {
    shape.addEventListener("mouseenter", () => {
      if (!APP_DATA) return;
      const dist = shape.dataset.district;
      const row = (APP_DATA.market?.by_district || []).find((d) => d.district === dist) || null;
      showMapDetail(dist, row);
    });
    shape.addEventListener("click", () => {
      const dist = shape.dataset.district;
      const sel = document.getElementById("f-district");
      if (sel) {
        sel.value = dist;
        renderListingsTable();
      }
      document.getElementById("tab-listings")?.click();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });
}

document.addEventListener("DOMContentLoaded", () => {
  initInteractions();
  loadData();
});
