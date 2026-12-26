import ServerDataRefresh from "@/components/ServerDataRefresh";
import { getMetrics, getPortfolios } from "@/lib/api";
import { formatCurrency, formatPercent, formatPrice, formatRatio, toneForSign } from "@/lib/format";
import { METRIC_DEFINITIONS } from "@/lib/metricDefinitions";
import { observedOrNull } from "@/lib/metrics";
import ProvenanceBand from "@/components/ProvenanceBand";
import FiguresBasis from "@/components/FiguresBasis";
import HeroStat from "@/components/HeroStat";
import StatTile from "@/components/StatTile";
import WinLossCard from "@/components/WinLossCard";
import RMultipleCard from "@/components/RMultipleCard";
import CostAdjustedExpectancy from "@/components/CostAdjustedExpectancy";
import BreakdownTable from "@/components/BreakdownTable";
import EquityCurve from "@/components/EquityCurve";
import DateRangeFilter from "@/components/DateRangeFilter";
import { closedDateRange } from "@/lib/dateRange";
import { portfolioFilter, selectPortfolio } from "@/lib/portfolio";
import Page from "@/components/Page";

export default async function OverviewPage({
  searchParams,
}: {
  searchParams: Promise<{ source?: string; from?: string; to?: string; account?: string }>;
}) {
  const { source, from, to, account } = await searchParams;
  const view = source === "all" ? "all" : "live";
  const range = closedDateRange({ from, to });

  const portfolios = await getPortfolios(view === "all" ? undefined : "live");
  const portfolio = selectPortfolio(portfolios, account, view);
  const chosen = portfolio && portfolioFilter(portfolio);
  const scope = chosen ? chosen.source : view === "all" ? undefined : "live";
  // An account's trades have one source, so its view is live or it is not.
  const bandSource = scope === "live" ? "live" : "all";
  const filter = { ...range, ...(chosen && { backend: chosen.backend, account: chosen.account }) };

  const [metrics, liveMetrics] = await Promise.all([
    getMetrics(scope, filter),
    scope === undefined ? getMetrics("live", range) : null,
  ]);
  const nLiveClosed = liveMetrics?.n_closed ?? (scope === "live" ? metrics.n_closed : 0);
  const winRate = observedOrNull(metrics.n_closed, metrics.win_rate);
  const expectancy = observedOrNull(metrics.n_closed, metrics.expectancy);
  const closedTradePnl = observedOrNull(metrics.n_closed, metrics.total_pnl);
  const maxDrawdown = observedOrNull(metrics.n_closed, metrics.max_drawdown);

  return (
    <Page>
      <ServerDataRefresh />
      <HeroStat
        label="Closed-trade net P&L"
        value={formatCurrency(closedTradePnl)}
        tone={toneForSign(closedTradePnl)}
        qualifier={
          <>
            <span className="num">{metrics.n_closed}</span> closed ·{" "}
            <span className="num">{formatPercent(winRate)}</span> win ·{" "}
            <span className="num">{metrics.n_open}</span> open
          </>
        }
      >
        <FiguresBasis metrics={metrics} portfolios={portfolio ? [portfolio] : portfolios} />
        <ProvenanceBand
          source={bandSource}
          nClosed={metrics.n_closed}
          nLiveClosed={nLiveClosed}
          range={range}
        />
      </HeroStat>

      <DateRangeFilter range={range} scope={view} portfolios={portfolios} portfolio={portfolio} />
      <div className="grid-8-4">
        <EquityCurve points={metrics.equity} />
        <WinLossCard
          nWins={metrics.n_wins}
          nLosses={metrics.n_losses}
          nBreakeven={metrics.n_breakeven}
          winRate={winRate}
          avgWin={observedOrNull(metrics.n_wins, metrics.avg_win)}
          avgLoss={observedOrNull(metrics.n_losses, metrics.avg_loss)}
        />
      </div>

      <div className="stat-grid">
        <StatTile
          label="Expectancy"
          definition={METRIC_DEFINITIONS.expectancy}
          value={formatCurrency(expectancy)}
          tone={toneForSign(expectancy)}
        />
        <StatTile
          label="Profit factor"
          definition={METRIC_DEFINITIONS.profitFactor}
          value={metrics.profit_factor === null ? "—" : formatRatio(metrics.profit_factor)}
          tone={
            metrics.profit_factor === null
              ? "muted"
              : metrics.profit_factor >= 1
                ? "positive"
                : "negative"
          }
        />
        <StatTile
          label="Max drawdown"
          definition={METRIC_DEFINITIONS.maxDrawdown}
          value={
            maxDrawdown === null
              ? "—"
              : `${formatPrice(maxDrawdown)} (${formatPercent(metrics.max_drawdown_pct)})`
          }
          tone={maxDrawdown === null ? "muted" : toneForSign(-maxDrawdown)}
        />
        <StatTile
          label="Avg bars held"
          definition={METRIC_DEFINITIONS.avgBarsHeld}
          value={formatRatio(observedOrNull(metrics.n_closed, metrics.avg_bars_held))}
        />
      </div>

      <div className="grid-6-6">
        <CostAdjustedExpectancy recordedExpectancy={expectancy} />
        <RMultipleCard
          avgR={observedOrNull(metrics.n_closed, metrics.avg_r_multiple)}
          avgWinR={observedOrNull(metrics.n_wins, metrics.avg_win_r)}
          avgLossR={observedOrNull(metrics.n_losses, metrics.avg_loss_r)}
        />
      </div>

      <div className="grid-6-6">
        <BreakdownTable title="By regime" rows={metrics.by_regime} />
        <BreakdownTable title="By ticker" rows={metrics.by_ticker} />
      </div>
    </Page>
  );
}
