import { useMemo } from 'react';
import {
  BAR_CHART_H,
  BAR_CHART_W,
  BAR_PAD,
  BAR_PAD_MOBILE,
  chartFontSizes,
  formatBarValue,
  formatEuroAxis,
  useMobileChartLayout,
} from './chartBarShared';

export default function BarColumnChart({
  series,
  chartW = BAR_CHART_W,
  chartH = BAR_CHART_H,
  barColor = '#22c55e',
  forecastColor = '#38bdf8',
  barMutedOpacity = 0.55,
  highlightIndex = null,
  ariaLabel = 'Grafico a colonne',
  svgClassName = 'bar-column-chart-svg',
  emptyClassName = 'bar-column-chart-empty',
  maxXLabels = 12,
}) {
  const mobile = useMobileChartLayout();
  const pad = mobile ? BAR_PAD_MOBILE : BAR_PAD;
  const fs = chartFontSizes(mobile);
  const plotW = chartW - pad.left - pad.right;
  const plotH = chartH - pad.top - pad.bottom;

  const chart = useMemo(() => {
    if (!series.length) return null;
    const maxVal = Math.max(
      ...series.map((p) => Math.max(Number(p.value) || 0, Number(p.forecast) || 0)),
      1,
    );
    const barGap = 4;
    const barW = Math.max(4, (plotW - barGap * (series.length - 1)) / series.length);

    const bars = series.map((p, i) => {
      const value = Number(p.value) || 0;
      const forecast = Number(p.forecast) || 0;
      const showForecast = forecast > value;
      const remaining = showForecast ? forecast - value : 0;
      const h = value > 0 ? (value / maxVal) * plotH : 0;
      const remainingH = remaining > 0 ? (remaining / maxVal) * plotH : 0;
      const totalH = h + remainingH;
      const x = pad.left + i * (barW + barGap);
      // Verde dal basso: 0 → attuale
      const y = pad.top + plotH - h;
      // Azzurro SOLO sopra il verde: attuale → proiezione
      const remainingY = pad.top + plotH - totalH;
      return {
        ...p,
        value,
        forecast: showForecast ? forecast : null,
        remaining: showForecast ? remaining : null,
        x,
        y,
        remainingY,
        w: barW,
        h,
        remainingH,
        totalH,
        i,
      };
    });

    const yTicks = [0, maxVal * 0.5, maxVal];
    return { bars, maxVal, yTicks };
  }, [series, plotW, plotH, pad.left, pad.top]);

  if (!chart) {
    return (
      <div className={emptyClassName}>Nessun dato nel periodo selezionato.</div>
    );
  }

  const { bars, maxVal, yTicks } = chart;
  const xLabelStride = series.length <= maxXLabels
    ? 1
    : Math.ceil(series.length / maxXLabels);

  return (
    <svg
      className={svgClassName}
      viewBox={`0 0 ${chartW} ${chartH}`}
      role="img"
      aria-label={ariaLabel}
    >
      {yTicks.map((tick) => {
        const y = pad.top + plotH - (tick / maxVal) * plotH;
        return (
          <g key={tick}>
            <line x1={pad.left} y1={y} x2={chartW - pad.right} y2={y} className="bar-column-chart-grid" />
            <text
              x={pad.left - 8}
              y={y + 4}
              textAnchor="end"
              className="bar-column-chart-axis"
              fontSize={fs.axisY}
            >
              {formatEuroAxis(tick)}
            </text>
          </g>
        );
      })}
      {bars.map((b) => {
        const isHighlight = highlightIndex != null && b.i === highlightIndex;
        const hasForecast = b.forecast != null && b.remainingH > 0;
        const compact = b.w < (mobile ? 22 : 18);
        const showTopLabel = (hasForecast ? b.forecast : b.value) > 0 && b.w >= 10;
        const topY = hasForecast ? b.remainingY : b.y;
        const topH = hasForecast ? b.totalH : b.h;
        const topLabelInside = showTopLabel && topH >= (mobile ? 26 : 22);
        const topLabelY = topLabelInside
          ? topY + (mobile ? 16 : 14)
          : Math.max(pad.top + 10, topY - 6);
        const topValueClass = [
          'bar-column-chart-value',
          isHighlight ? 'bar-column-chart-value--highlight' : '',
          hasForecast ? 'bar-column-chart-value--forecast' : '',
          topLabelInside ? 'bar-column-chart-value--inside' : '',
          compact ? 'bar-column-chart-value--compact' : '',
        ].filter(Boolean).join(' ');

        // Etichetta sull'incasso reale se la fascia verde è abbastanza alta
        const showActualLabel = hasForecast && b.h >= (mobile ? 22 : 20) && b.w >= 12;

        return (
          <g key={`${b.label}-${b.i}`}>
            {/* Verde: incasso effettivo finora */}
            {b.h > 0 && (
              <rect
                x={b.x}
                y={b.y}
                width={b.w}
                height={b.h}
                rx={hasForecast ? 0 : 3}
                ry={hasForecast ? 0 : 3}
                fill={barColor}
                fillOpacity={isHighlight || hasForecast ? 1 : barMutedOpacity}
              >
                <title>
                  {hasForecast
                    ? `${b.label}: incassato € ${b.value.toFixed(2)} · proiezione fine mese € ${b.forecast.toFixed(2)}`
                    : `${b.label}: € ${b.value.toFixed(2)}`}
                </title>
              </rect>
            )}
            {/* Azzurro: solo la quota ancora da raggiungere (fino alla proiezione) */}
            {hasForecast && (
              <rect
                x={b.x}
                y={b.remainingY}
                width={b.w}
                height={b.remainingH}
                rx={3}
                fill={forecastColor}
                fillOpacity={0.85}
                className="bar-column-chart-forecast"
              >
                <title>
                  {`${b.label}: ancora € ${b.remaining.toFixed(2)} per arrivare a € ${b.forecast.toFixed(2)} (media giorni aperti)`}
                </title>
              </rect>
            )}
            {/* Arrotondamento basso sul verde quando c'è lo stack */}
            {hasForecast && b.h > 0 && (
              <rect
                x={b.x}
                y={b.y + Math.max(0, b.h - 3)}
                width={b.w}
                height={Math.min(3, b.h)}
                fill={barColor}
                fillOpacity={1}
              />
            )}
            {showActualLabel && (
              <text
                x={b.x + b.w / 2}
                y={b.y + b.h / 2 + 4}
                textAnchor="middle"
                className="bar-column-chart-value bar-column-chart-value--inside bar-column-chart-value--actual"
                fontSize={compact ? fs.compact : fs.value}
              >
                {formatBarValue(b.value)}
              </text>
            )}
            {showTopLabel && (
              <text
                x={b.x + b.w / 2}
                y={topLabelY}
                textAnchor="middle"
                className={topValueClass}
                fontSize={compact ? fs.compact : fs.value}
              >
                {formatBarValue(hasForecast ? b.forecast : b.value)}
              </text>
            )}
            {(series.length <= maxXLabels
              || b.i % xLabelStride === 0
              || b.i === series.length - 1) && (
              <text
                x={b.x + b.w / 2}
                y={chartH - (mobile ? 10 : 8)}
                textAnchor="middle"
                className="bar-column-chart-axis bar-column-chart-axis--x"
                fontSize={fs.axisX}
              >
                {b.label}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
