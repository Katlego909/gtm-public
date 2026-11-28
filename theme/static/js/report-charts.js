// Radar chart and score ring for the assessment report. Shared by the gtm and
// dashboard base templates, so the report renders the same wherever it is hosted.
// Lives in a file (not in the swapped content) so it is always available
// regardless of whether HTMX re-executes inline scripts.

function initRadarChart() {
  const radarCanvas = document.getElementById('radar');
  if (!radarCanvas) return;

  const labelsEl = document.getElementById('js-radar-labels');
  const valuesEl = document.getElementById('js-radar-values');
  if (!labelsEl || !valuesEl) return;

  try {
      const labels = JSON.parse(labelsEl.textContent);
      const values = JSON.parse(valuesEl.textContent);

      const existingChart = Chart.getChart(radarCanvas);
      if (existingChart) existingChart.destroy();

      const datasets = [{
        label: 'Your GTM Performance',
        data: values,
        fill: true,
        backgroundColor: 'rgba(184, 83, 15, 0.2)',
        borderColor: '#B8530F',
        borderWidth: 3,
        pointBackgroundColor: '#B8530F',
        pointBorderColor: '#fff',
        pointBorderWidth: 2,
        pointRadius: 6,
        pointHoverRadius: 8,
        pointHoverBackgroundColor: '#fff',
        pointHoverBorderColor: '#B8530F',
        pointHoverBorderWidth: 3
      }];

      // Optional "last time" overlay dataset -- only present when the
      // results view found a qualifying prior assessment to compare
      // against (see gtm/score_comparison.py). Flat, no fill, dashed
      // border so it reads as a reference line rather than competing
      // visually with the current (solid, filled) dataset.
      const previousValuesEl = document.getElementById('js-radar-previous-values');
      if (previousValuesEl) {
        const previousValues = JSON.parse(previousValuesEl.textContent);
        datasets.push({
          label: 'Last Assessment',
          data: previousValues,
          fill: false,
          backgroundColor: 'rgba(107, 114, 128, 0)',
          borderColor: '#6B7280',
          borderWidth: 2,
          borderDash: [6, 4],
          pointBackgroundColor: '#6B7280',
          pointBorderColor: '#fff',
          pointBorderWidth: 2,
          pointRadius: 4,
          pointHoverRadius: 6,
          pointHoverBackgroundColor: '#fff',
          pointHoverBorderColor: '#6B7280',
          pointHoverBorderWidth: 2
        });
      }

      new Chart(radarCanvas, {
        type: 'radar',
        data: {
          labels: labels,
          datasets: datasets
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: { duration: 600, easing: 'easeOutQuart' },
          scales: {
            r: {
              min: 0, max: 5, beginAtZero: true,
              ticks: { backdropColor: 'rgba(255, 255, 255, 0.9)', color: '#6B7280', stepSize: 1, callback: v => v + '/5' },
              grid: { color: 'rgba(0, 0, 0, 0.08)' },
              angleLines: { color: 'rgba(0, 0, 0, 0.1)' },
              pointLabels: { color: '#1F2937', font: { size: 13, weight: '600' }, padding: 10 }
            }
          },
          plugins: {
            // Only worth showing when there's a second ("Last
            // Assessment") dataset to distinguish -- a single-series
            // chart doesn't need a legend for its own label.
            legend: {
              display: datasets.length > 1,
              labels: { color: '#374151', font: { size: 12, weight: '600' }, usePointStyle: true, padding: 16 }
            },
            tooltip: {
              enabled: true,
              backgroundColor: 'rgba(17, 24, 39, 0.95)',
              padding: 12,
              displayColors: datasets.length > 1,
              callbacks: {
                label: function(context) {
                  const score = context.parsed.r;
                  const percentage = ((score / 5) * 100).toFixed(0);
                  const prefix = datasets.length > 1 ? `${context.dataset.label}: ` : '';
                  return [`${prefix}Score: ${score.toFixed(2)}/5.0`, `Performance: ${percentage}%`];
                }
              }
            }
          }
        }
      });
  } catch (e) {
      console.error("Error parsing radar chart data:", e);
  }
}

function animateProgressRing() {
  // finalValue/w are read from immutable data-* attributes (set once at
  // server-render time), not the element's current style/attribute --
  // this function can be re-invoked after an htmx navigation, so reading
  // "current" state would race: a second invocation landing mid-animation
  // would capture the temporary 0% and permanently lock it in.
  // Animations start on the next frame (no artificial pre-delay) and are
  // kept short so the final numbers settle quickly.
  const progressRing = document.getElementById('progressRing');
  if (progressRing) {
    const finalValue = progressRing.dataset.final;
    progressRing.setAttribute('stroke-dasharray', '0, 100');
    progressRing.style.transition = 'none';
    requestAnimationFrame(() => requestAnimationFrame(() => {
      progressRing.style.transition = 'stroke-dasharray 0.6s ease-out';
      progressRing.setAttribute('stroke-dasharray', `${finalValue}, 100`);
    }));
  }

  document.querySelectorAll('.h-3.rounded-full.transition-all').forEach((bar, index) => {
    const w = (bar.dataset.pct || '0') + '%';
    bar.style.width = '0%';
    setTimeout(() => {
      bar.style.transition = 'width 0.6s ease-out';
      bar.style.width = w;
    }, 30 + (index * 40));
  });
}

function initResultsCharts() {
  initRadarChart();
  animateProgressRing();
}

initResultsCharts();

// Re-run after an HTMX navigation into #main-content. Polling partials swap their
// own small targets every few seconds and must not re-animate the chart.
document.body.addEventListener('htmx:afterSwap', function (evt) {
  if (!evt.detail.target || evt.detail.target.id !== 'main-content') return;
  requestAnimationFrame(initResultsCharts);
});
