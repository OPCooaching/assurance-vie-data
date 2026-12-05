// Independent chart: the observed portfolio never replaces the origin witness.
(async function () {
  const host = document.querySelector('main');
  if (!host) return;
  const response = await fetch('data/bernard-real.json', {cache: 'no-store'});
  if (!response.ok) throw new Error('Suivi réel indisponible');
  const data = await response.json();
  const snapshot = data.latest_snapshot;
  const segment = data.segments.at(-1);
  const last = segment.valuations.at(-1);
  const section = document.createElement('section');
  section.className = 'card';
  section.id = 'bernard-real';
  const esc = text => String(text).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const date = d => String(d).split('-').reverse().join('/');
  section.innerHTML = '<h2>Portefeuille réel de Bernard</h2>' +
    '<p>Relevé du <strong>' + date(snapshot.as_of_date) + '</strong>. ' +
    'Les nouvelles positions servent au suivi à partir de ce relevé. Le portefeuille d’origine et les décisions théoriques restent conservés.</p>' +
    '<p>' + (last.status === 'observed' ? 'Dernier point observé' : 'Dernière valeur estimée') + ' au ' + date(last.date) + ' : <strong>' + 'indice ' + Number(last.index).toFixed(2) + '</strong>.</p>' +
    '<p class="muted">Comparaison en base 100 au ' + date(snapshot.as_of_date) + '. Après le relevé, la courbe du portefeuille réel est une estimation sur les positions connues. Les retraits effectivement réalisés et les prochains relevés permettront de la rapprocher du contrat.</p>' +
    '<p class="muted chart-comparison-help" hidden>Coche une courbe pour l’afficher. Les deux premières sont déjà sélectionnées.</p>' +
    '<div class="chart-legend chart-comparison-options" aria-label="Courbes à afficher"></div>' +
    '<div style="height:340px" class="chart-comparison-plot"><canvas aria-label="Suivi du portefeuille réel depuis le dernier relevé" role="img"></canvas></div>' +
    '<details><summary>Positions du dernier relevé et limites</summary><div class="table-wrap"><table><thead><tr><th>Support</th><th>Poids</th></tr></thead><tbody>' +
    snapshot.holdings.map(h => '<tr><td>' + esc(h.support_name) + '</td><td>' + Number(h.weight_pct).toFixed(2) + ' %</td></tr>').join('') +
    '</tbody></table></div><p>Netissima est conservé à sa valeur constatée jusqu’aux intérêts confirmés. Les prix de référence du relevé sont arrondis. Les frais et retraits futurs ne sont pas anticipés. Les courbes théoriques sont recalées sur leur dernier point publié avant le relevé. Les données manquantes restent signalées.</p></details>';
  const banner = document.querySelector('#review-banner');
  if (banner) banner.after(section); else host.prepend(section);
  if (last.pending_supports.length) {
    const warning = document.createElement('p');
    warning.className = 'muted';
    warning.textContent = 'Valorisation provisoire : ' + last.pending_supports.length + ' support(s) utilisent un cours antérieur.';
    section.append(warning);
  }
  const canvas = section.querySelector('canvas');
  if (typeof Chart !== 'function') {
    section.querySelector('.chart-comparison-plot')?.setAttribute('hidden', '');
    return;
  }
  const palette = ['#99abb8', '#ffd166', '#a78bfa', '#38bdf8', '#e05263'];
  const chart = new Chart(canvas, {
    type: 'line',
    data: {
      labels: segment.dates,
      datasets: segment.series.map((series, index) => ({
        label: series.label,
        data: series.values,
        borderColor: index === 0 ? '#35c78a' : palette[index % palette.length],
        borderWidth: index === 0 ? 4 : 2,
        pointRadius: segment.dates.length < 10 ? 3 : 0,
        spanGaps: false,
        hidden: index > 1
      }))
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: {mode: 'index', intersect: false},
      plugins: {legend: {display: false}},
      scales: {
        x: {ticks: {color: '#99abb8'}},
        y: {ticks: {color: '#99abb8'}, title: {
          display: true, text: 'Base 100 au dernier relevé', color: '#99abb8'
        }}
      }
    }
  });
  const options = section.querySelector('.chart-comparison-options');
  const help = section.querySelector('.chart-comparison-help');
  if (!options || !help) return;
  help.hidden = false;
  chart.data.datasets.forEach((dataset, index) => {
    const label = document.createElement('label');
    const toggle = document.createElement('input');
    toggle.type = 'checkbox';
    toggle.checked = !dataset.hidden;
    toggle.addEventListener('change', () => {
      chart.setDatasetVisibility(index, toggle.checked);
      chart.update();
    });
    label.append(toggle, ' ' + dataset.label);
    options.append(label);
  });
})().catch(error => {
  console.error('Bernard réel:', error);
  const p = document.createElement('p');
  p.textContent = 'Le suivi du portefeuille réel n’a pas pu être chargé.';
  document.querySelector('main')?.prepend(p);
});
