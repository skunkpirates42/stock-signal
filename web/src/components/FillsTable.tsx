import DataTable from "@/components/DataTable";
import type { Trade } from "@/lib/types";
import { provenance } from "@/lib/execution";
import { formatCurrency, formatPrice, formatTimestamp } from "@/lib/format";
import { shareOfMax } from "@/lib/scale";

export interface FillsTableProps {
  trades: Trade[];
}

function outcomeClass(outcome: Trade["outcome"]): string {
  if (outcome === "WIN") return "tone-positive";
  if (outcome === "LOSS") return "tone-negative";
  return "tone-muted";
}

// Local exits are journaled as "...T14:00", Alpaca exits as "... 14:00", so text does not sort
// by time. A time without a zone is UTC. Trades without a readable time go last.
function exitTime(trade: Trade): number {
  const raw = (trade.exit_at ?? trade.closed_at ?? "").replace(" ", "T");
  const time = Date.parse(/(Z|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : `${raw}Z`);
  return Number.isNaN(time) ? 0 : time;
}

export default function FillsTable({ trades }: FillsTableProps) {
  const sorted = [...trades].sort((a, b) => exitTime(b) - exitTime(a));
  const shares = shareOfMax(sorted.map((trade) => trade.pnl ?? 0));

  return (
    <div className="fills-table stack">
      <h2>Recent fills</h2>
      <DataTable caption="Recent fills">
        <thead>
          <tr>
            <th>Ticker</th>
            <th>Direction</th>
            <th className="num">Entry</th>
            <th className="num">Exit</th>
            <th>Outcome</th>
            <th className="num">P&amp;L</th>
            <th className="num">Bars held</th>
            <th>Closed</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((trade, index) => (
            <tr key={trade.id}>
              <td>
                {trade.ticker}{" "}
                <small>
                  {provenance(trade)} · {trade.account ?? "unknown account"}
                </small>
              </td>
              <td>{trade.direction}</td>
              <td className="num">{formatPrice(trade.entry)}</td>
              <td className="num">{formatPrice(trade.exit_price)}</td>
              <td className={outcomeClass(trade.outcome)}>{trade.outcome}</td>
              <td
                className={`pnl-cell num ${trade.pnl !== null && trade.pnl >= 0 ? "tone-positive" : "tone-negative"}`}
              >
                <span
                  className="cell-bar"
                  style={{ width: `${shares[index] * 100}%` }}
                  aria-hidden="true"
                />
                <span className="cell-value">{formatCurrency(trade.pnl)}</span>
              </td>
              <td className="num">{trade.bars_held ?? "—"}</td>
              <td>{formatTimestamp(trade.exit_at ?? trade.closed_at)}</td>
            </tr>
          ))}
          {sorted.length === 0 && (
            <tr>
              <td colSpan={8} className="data-table-empty">
                No closed trades yet.
              </td>
            </tr>
          )}
        </tbody>
      </DataTable>
    </div>
  );
}
