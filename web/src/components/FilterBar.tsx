import type { Direction } from "@/lib/types";
import type { SignalCriteria } from "@/lib/filters";
import Segmented from "@/components/Segmented";
import { formatRatio } from "@/lib/format";

export interface FilterBarProps {
  criteria: SignalCriteria;
  tickers: string[];
  onChange: (criteria: SignalCriteria) => void;
}

export default function FilterBar({ criteria, tickers, onChange }: FilterBarProps) {
  return (
    <div className="filter-bar">
      <label className="filter-field">
        <span className="micro">Ticker</span>
        <select
          name="ticker"
          value={criteria.ticker ?? ""}
          onChange={(e) => onChange({ ...criteria, ticker: e.target.value || undefined })}
        >
          <option value="">All</option>
          {tickers.map((ticker) => (
            <option key={ticker} value={ticker}>
              {ticker}
            </option>
          ))}
        </select>
      </label>

      <div className="filter-field">
        <span className="micro">Direction</span>
        <Segmented
          label="Direction"
          value={criteria.direction}
          onChange={(direction) => onChange({ ...criteria, direction })}
          options={[
            { value: undefined, label: "Any" },
            { value: "LONG" as Direction, label: "Long" },
            { value: "SHORT" as Direction, label: "Short" },
            { value: "WAIT" as Direction, label: "Wait" },
          ]}
        />
      </div>

      <label className="filter-field">
        <span className="micro">WAIT signals</span>
        <span className="filter-toggle">
          <input
            type="checkbox"
            name="include_wait"
            value="true"
            checked={criteria.direction === "WAIT" || !criteria.hideWait}
            disabled={!!criteria.direction}
            onChange={(e) => onChange({ ...criteria, hideWait: !e.target.checked })}
          />
          Include WAIT
        </span>
      </label>

      <label className="filter-field">
        <span className="micro">Min confidence: {formatRatio(criteria.minConfidence ?? 0)}</span>
        <input
          type="range"
          name="min_confidence"
          min={0}
          max={1}
          step={0.01}
          value={criteria.minConfidence ?? 0}
          onChange={(e) => onChange({ ...criteria, minConfidence: Number(e.target.value) })}
        />
      </label>

      <label className="filter-field">
        <span className="micro">From (UTC, inclusive)</span>
        <input
          type="date"
          name="from"
          value={criteria.from ?? ""}
          onChange={(e) => onChange({ ...criteria, from: e.target.value || undefined })}
        />
      </label>

      <label className="filter-field">
        <span className="micro">To (UTC, inclusive)</span>
        <input
          type="date"
          name="to"
          value={criteria.to ?? ""}
          onChange={(e) => onChange({ ...criteria, to: e.target.value || undefined })}
        />
      </label>
    </div>
  );
}
