const strategyColors = {
  'Bernard réel': '#ffffff',
  'Bernard origine': '#a5b3bd',
  'Références académiques': '#54a8d1',
  'Famille ChatGPT': '#e0b461',
  'Famille Claude': '#b79bda',
  'sixty-forty': '#58c9f3',
  'permanent-portfolio': '#f6c563',
  'faber-trend': '#baa2fb',
  'academic-momentum': '#5ddaab',
  'Variante Momentum · ETF': '#ff9c6a',
  'Variante Momentum · OPCVM': '#e89ae9',
  'Variante Momentum · Actions': '#94d851',
  'ChatGPT A': '#ffd166',
  'ChatGPT B': '#35c78a',
  'ChatGPT C': '#a78bfa',
  'ChatGPT D': '#e86d81',
  'ChatGPT E': '#4cc9f0',
  'Claude A': '#81a8ff',
  'Claude B': '#e9a978',
  'Claude C': '#8ed8cc',
  'Claude D': '#fa859b',
  'Claude E': '#e0abef',
  'Claude F': '#f5dc8c',
  'Claude G': '#a8d975',
  'Claude H': '#a2bbeb'
};

const strategyColorAliases = {
  'Académiques · moyenne': 'Références académiques',
  '60/40 mondial adapté': 'sixty-forty',
  'Harry Browne adapté': 'permanent-portfolio',
  'Harry Browne — Permanent Portfolio adapté': 'permanent-portfolio',
  'Harry Browne - Permanent Portfolio adapté': 'permanent-portfolio',
  'Faber Trend 10 mois': 'faber-trend',
  'Faber Trend 10 mois - World': 'faber-trend',
  'Momentum académique 12 mois': 'academic-momentum',
  'Momentum 12 mois - adaptation long-only': 'academic-momentum',
  'chatgpt-momentum-mensuel': 'ChatGPT A',
  'chatgpt-volatilite-pilotee': 'ChatGPT B',
  'chatgpt-regime-macro-financier': 'ChatGPT C',
  'chatgpt-hybride-selection-protection': 'ChatGPT D',
  'chatgpt-weekly-open-analysis': 'ChatGPT E',
  'claude-socle-satellites': 'Claude A',
  'claude-risque-cible': 'Claude B',
  'claude-double-filtre': 'Claude C',
  'claude-momentum-multi': 'Claude D',
  'claude-momentum-prudent': 'Claude E',
  'claude-dispersion': 'Claude F',
  'claude-contrarien': 'Claude G',
  'claude-dollar-energie': 'Claude H'
};

function colorFor(label) {
  const name = String(label ?? '').replaceAll('_', '-');
  const strategy = name.match(/^(?:ChatGPT|Claude) [A-Z]\b/)?.[0];
  const family = name.match(/^(ChatGPT|Claude)(?:\s*\(|\s*·|\s*—|$)/)?.[1];
  const historical = name.split(' — ')[0];
  const key = strategyColorAliases[name] || strategy || (family && 'Famille ' + family) || historical;
  return Object.hasOwn(strategyColors, key) ? strategyColors[key] : '#a5b3bd';
}

function swatch(label) {
  return '<span class="swatch" aria-hidden="true" style="background:' + colorFor(label) + '"></span>';
}

document.addEventListener?.('DOMContentLoaded', () => {
  for (const mark of document.querySelectorAll('[data-series-color]')) {
    mark.style.backgroundColor = colorFor(mark.dataset.seriesColor);
  }
});
