(function () {
  const section = document.querySelector('[data-portfolio-chart]');
  const scope = section?.dataset?.portfolioChart;
  if (!scope) return;

  const families = {
    academic: {
      label: 'Académiques',
      matches: name => ['60/40 mondial adapté', 'Harry Browne adapté',
        'Faber Trend 10 mois', 'Momentum académique 12 mois'].includes(name),
    },
    chatgpt: {label: 'ChatGPT', matches: name => name.startsWith('ChatGPT ')},
    claude: {label: 'Claude', matches: name => name.startsWith('Claude ')}
  };
  const index = new Intl.NumberFormat('fr-FR', {maximumFractionDigits: 2});
  const shortDate = new Intl.DateTimeFormat('fr-FR', {day: 'numeric', month: 'short', timeZone: 'UTC'});
  const fullDate = new Intl.DateTimeFormat('fr-FR', {dateStyle: 'long', timeZone: 'UTC'});
  const day = value => Date.parse(value + 'T00:00:00Z') / 86400000;
  const date = value => new Date(value * 86400000);
  const iso = value => date(value).toISOString().slice(0, 10);
  const pct = new Intl.NumberFormat('fr-FR', {style: 'percent', maximumFractionDigits: 2, signDisplay: 'exceptZero'});
  const percent = value => pct.format(value / 100);
  const labelOrder = (a, b) => a.label.localeCompare(b.label, 'fr');
  const byFamily = (series, family) => series.filter(curve => family.matches(curve.label));

  function toCurve(curve, dates, variant = false) {
    return {
      label: curve.label, variant,
      points: dates.map((when, i) => ({
        x: day(when),
        y: Number.isFinite(curve.values[i]) ? curve.values[i] - 100 : null,
      })),
    };
  }

  function comparisons(data, actors) {
    const real = {
      label: 'Bernard réel', reference: true,
      points: data.segments.flatMap(segment => segment.valuations.map(row => ({
        x: day(row.date), y: row.account_change_pct ?? null,
      }))),
    };
    const benchmarks = Object.entries(actors).flatMap(([actor, payload]) => {
      const members = byFamily(payload.series || [], families[actor]);
      if (scope !== 'overview') {
        if (actor !== 'academic') members.sort(labelOrder);
        return members.map(curve => toCurve(curve, payload.dates));
      }
      if (!members.length) return [];
      const values = payload.dates.map((_, i) => {
        const points = members.map(curve => curve.values[i]);
        return points.every(Number.isFinite) ? points.reduce((a, b) => a + b, 0) / points.length : null;
      });
      return [toCurve({label: families[actor].label + ' · moyenne', values}, payload.dates)];
    });
    const variant = actors.academic?.bernard_momentum;
    const variants = (variant?.series || []).map(curve => toCurve(curve, variant.dates, true));
    return [real, ...benchmarks, ...variants];
  }

  function setUpPeriod(chart, bounds) {
    const start = section.querySelector('.portfolio-start');
    const end = section.querySelector('.portfolio-end');
    const preset = section.querySelector('.portfolio-preset');
    const fullRange = section.querySelector('.portfolio-chart-period');
    const [first, last] = bounds;
    start.min = end.min = iso(first);
    start.max = end.max = iso(last);
    start.value = iso(first);
    end.value = iso(last);

    function show() {
      const from = day(start.value);
      const to = day(end.value);
      if (!Number.isFinite(from) || !Number.isFinite(to)) return;
      if (from > to) {
        fullRange.textContent = 'La date de début doit précéder la date de fin.';
        return;
      }
      const min = Math.max(first, from);
      const max = Math.min(last, to);
      if (min > max) return;
      chart.options.scales.x.min = min === max ? min - 0.5 : min;
      chart.options.scales.x.max = min === max ? max + 0.5 : max;
      chart.options.scales.x.ticks.stepSize = Math.max(1, Math.ceil((max - min) / 6));
      fullRange.textContent = 'Du ' + fullDate.format(date(min)) + ' au ' + fullDate.format(date(max)) + '.';
      chart.update();
    }

    preset.addEventListener('change', () => {
      if (preset.value === 'custom') return;
      end.value = iso(last);
      start.value = iso(preset.value === 'all' ? first : Math.max(first, last - Number(preset.value)));
      show();
    });
    [start, end].forEach(input => input.addEventListener('change', () => {
      preset.value = 'custom';
      show();
    }));
    show();
  }

  function draw(curves) {
    const canvas = section.querySelector('canvas');
    const legend = section.querySelector('.portfolio-legend');
    if (typeof Chart !== 'function') {
      section.querySelector('.portfolio-plot').hidden = true;
      legend.textContent = 'Graphique temporairement indisponible.';
      return;
    }
    const font = {family: '"Avenir Next", Avenir, "Trebuchet MS", sans-serif', size: 14};
    const chart = new Chart(canvas, {
      type: 'line',
      data: {
        datasets: curves.map(curve => ({
          label: curve.label,
          data: curve.points,
          borderColor: colorFor(curve.label),
          backgroundColor: colorFor(curve.label),
          borderWidth: curve.reference ? 4 : 2,
          order: curve.reference ? 0 : 1,
          pointRadius: curve.variant ? 3 : curve.reference ? 2 : 0,
          pointHoverRadius: 5,
          spanGaps: false
        }))
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: {mode: 'nearest', axis: 'x', intersect: false},
        layout: {padding: {top: 8, right: 12, bottom: 4}},
        plugins: {
          legend: {display: false},
          tooltip: {
            titleFont: font, bodyFont: font, bodySpacing: 6, padding: 12,
            callbacks: {
              title: entries => fullDate.format(date(entries[0].parsed.x)),
              label: item => item.dataset.label + '  ' + percent(item.parsed.y)
            }
          }
        },
        scales: {
          x: {
            type: 'linear',
            grid: {display: false},
            ticks: {
              color: '#d2dee6', font, padding: 10, autoSkip: true, maxTicksLimit: 6,
              minRotation: 0, maxRotation: 0,
              callback: value => Number.isInteger(value) ? shortDate.format(date(value)) : ''
            }
          },
          y: {
            grid: {color: 'rgba(175, 205, 218, .14)'},
            ticks: {font, padding: 8, color: '#d2dee6', maxTicksLimit: 7},
            title: {display: true, text: 'Évolution (%)', color: '#d2dee6', font}
          }
        }
      }
    });
    chart.data.datasets.forEach((curve, position) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.setAttribute('aria-pressed', 'true');
      button.setAttribute('aria-controls', canvas.id);
      const line = document.createElement('span');
      line.className = 'portfolio-legend-line';
      line.style.setProperty('--curve-color', curve.borderColor);
      line.style.setProperty('--curve-width', curve.borderWidth + 'px');
      line.setAttribute('aria-hidden', 'true');
      button.append(line, curve.label);
      button.addEventListener('click', () => {
        const visible = !chart.isDatasetVisible(position);
        chart.setDatasetVisibility(position, visible);
        button.setAttribute('aria-pressed', String(visible));
        chart.update();
      });
      legend.append(button);
    });
    const timeline = curves.flatMap(curve => curve.points.map(point => point.x));
    setUpPeriod(chart, [Math.min(...timeline), Math.max(...timeline)]);
  }

  function writeSnapshot(data, last) {
    const status = section.querySelector('.portfolio-chart-status');
    if (last.pending_supports?.length) {
      const count = last.pending_supports.length;
      status.textContent = count === 1
        ? 'Valorisation provisoire de Bernard réel. Un support est valorisé à son dernier cours disponible.'
        : 'Valorisation provisoire de Bernard réel. ' + count + ' supports sont valorisés à leur dernier cours disponible.';
    }
    const details = section.querySelector('.portfolio-positions');
    if (!details) return;
    const rows = details.querySelector('tbody');
    data.latest_snapshot.holdings.forEach(holding => {
      const row = rows.insertRow();
      row.insertCell().textContent = holding.support_name;
      row.insertCell().textContent = index.format(holding.weight_pct) + ' %';
    });
    details.hidden = false;
  }

  async function load(path) {
    const response = await fetch(path, {cache: 'no-store'});
    if (!response.ok) throw new Error(path + ' indisponible');
    return response.json();
  }

  const actorKeys = scope === 'overview' ? Object.keys(families) : [scope];
  Promise.all([
    load('data/bernard-real.json'),
    Promise.all(actorKeys.map(async actor => [actor, await load('data/' + actor + '.json')])),
  ])
    .then(([data, entries]) => {
      const segment = data.segments.at(-1);
      const last = segment.valuations.at(-1);
      writeSnapshot(data, last);
      draw(comparisons(data, Object.fromEntries(entries)));
    })
    .catch(error => {
      console.error('Comparatif du portefeuille', error);
      section.querySelector('.portfolio-plot').hidden = true;
      section.querySelector('.portfolio-chart-period').textContent = 'Graphique temporairement indisponible.';
    });
})();
