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
  const date = value => new Date(value + 'T12:00:00Z');
  const labelOrder = (a, b) => a.label.localeCompare(b.label, 'fr');
  const byFamily = (series, family) => series.filter(curve => family.matches(curve.label));

  function comparisons(segment) {
    const real = segment.series.find(curve => curve.label.startsWith('Bernard réel'));
    if (!real) throw new Error('Courbe du portefeuille réel indisponible');
    const reference = {...real, label: 'Bernard réel', reference: true};
    if (scope !== 'overview') {
      const curves = byFamily(segment.series, families[scope]);
      if (scope !== 'academic') curves.sort(labelOrder);
      return [reference, ...curves];
    }
    const averages = Object.values(families).flatMap(family => {
      const members = byFamily(segment.series, family);
      if (!members.length) return [];
      const values = segment.dates.map((_, day) => {
        const points = members.map(curve => curve.values[day]);
        return points.every(Number.isFinite) ? points.reduce((a, b) => a + b, 0) / points.length : null;
      });
      return [{label: family.label + ' · moyenne', values}];
    });
    return [reference, ...averages];
  }

  function draw(segment, curves) {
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
        labels: segment.dates,
        datasets: curves.map(curve => ({
          label: curve.label,
          data: curve.values,
          borderColor: colorFor(curve.label),
          backgroundColor: colorFor(curve.label),
          borderWidth: curve.reference ? 4 : 2,
          order: curve.reference ? 0 : 1,
          pointRadius: curve.variant ? 3 : 0,
          pointHoverRadius: 5,
          spanGaps: false
        }))
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: {mode: 'index', intersect: false},
        layout: {padding: {top: 8, right: 12, bottom: 4}},
        plugins: {
          legend: {display: false},
          tooltip: {
            titleFont: font, bodyFont: font, bodySpacing: 6, padding: 12,
            callbacks: {
              title: entries => fullDate.format(date(entries[0].label)),
              label: item => item.dataset.label + '  ' + index.format(item.parsed.y)
            }
          }
        },
        scales: {
          x: {
            grid: {display: false},
            ticks: {
              color: '#d2dee6', font, padding: 10, autoSkip: true, maxTicksLimit: 6,
              minRotation: 0, maxRotation: 0,
              callback: (_, position) => shortDate.format(date(segment.dates[position]))
            }
          },
          y: {
            grid: {color: 'rgba(175, 205, 218, .14)'},
            ticks: {font, padding: 8, color: '#d2dee6', maxTicksLimit: 7},
            title: {display: true, text: 'Indice', color: '#d2dee6', font}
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

  function drawWithVariants(segment, variant) {
    const dates = [...new Set([...segment.dates, ...(variant.dates || [])])].sort();
    const align = (curve, sourceDates) => {
      const byDate = new Map(sourceDates.map((day, i) => [day, curve.values[i]]));
      return {...curve, values: dates.map(day => byDate.get(day) ?? null)};
    };
    const benchmarks = comparisons(segment).map(curve => align(curve, segment.dates));
    const variants = (variant.series || []).map(curve => align({...curve, variant: true}, variant.dates));
    draw({...segment, dates}, [...benchmarks, ...variants]);
  }

  const showVariants = scope === 'academic' || scope === 'overview';
  Promise.all([
    load('data/bernard-real.json'),
    showVariants ? load('data/academic.json').then(data => data.bernard_momentum || {}).catch(() => ({})) : {},
  ])
    .then(([data, variant]) => {
      const segment = data.segments.at(-1);
      const last = segment.valuations.at(-1);
      const range = section.querySelector('.portfolio-chart-period');
      range.textContent = 'Base 100 au relevé du ' + fullDate.format(date(segment.as_of_date))
        + '. Dernier point le ' + fullDate.format(date(last.date)) + '.';
      writeSnapshot(data, last);
      if (variant.signal_date) {
        range.textContent += ' Variante Momentum suivie à partir du ' + fullDate.format(date(variant.signal_date)) + '.';
      }
      drawWithVariants(segment, variant);
    })
    .catch(error => {
      console.error('Comparatif du portefeuille', error);
      section.querySelector('.portfolio-plot').hidden = true;
      section.querySelector('.portfolio-chart-period').textContent = 'Graphique temporairement indisponible.';
    });
})();
