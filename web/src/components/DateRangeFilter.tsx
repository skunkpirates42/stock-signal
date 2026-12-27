import Link from "next/link";
import type { DateRange } from "@/lib/dateRange";
import { portfolioKey, portfolioLabel, type Portfolio } from "@/lib/portfolio";
import Button from "@/components/Button";

export interface DateRangeFilterProps {
  range: DateRange;
  scope: "live" | "all";
  portfolios?: Portfolio[];
  /** The account shown; without one the view adds all of them together. */
  portfolio?: Portfolio;
}

export default function DateRangeFilter({
  range,
  scope,
  portfolios = [],
  portfolio,
}: DateRangeFilterProps) {
  const account = portfolio ? portfolioKey(portfolio) : "";
  const kept = new URLSearchParams();
  if (scope === "all") kept.set("source", "all");
  if (account && portfolios.length > 1) kept.set("account", account);
  const clearHref = kept.size ? `/?${kept}` : "/";
  return (
    <form
      // The fields are uncontrolled: a new address must also drop dates typed but not applied.
      key={`${scope}|${range.from}|${range.to}|${account}`}
      className="filter-bar date-range-filter"
      method="get"
      // Back would otherwise restore an account and dates that belong to other figures.
      autoComplete="off"
      aria-label="Closed-trade filters"
    >
      {scope === "all" && <input type="hidden" name="source" value="all" />}
      {portfolios.length > 1 && (
        <label className="filter-field">
          <span className="micro">Account</span>
          <select name="account" defaultValue={account}>
            {scope === "all" && <option value="">All accounts combined</option>}
            {portfolios.map((option) => (
              <option key={portfolioKey(option)} value={portfolioKey(option)}>
                {portfolioLabel(option)}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="filter-field">
        <span className="micro">Closed from</span>
        <input type="date" name="from" defaultValue={range.from} />
      </label>
      <label className="filter-field">
        <span className="micro">Closed to</span>
        <input type="date" name="to" defaultValue={range.to} />
      </label>
      <div className="date-range-actions">
        <Button type="submit">Apply</Button>
        {(range.from || range.to) && <Link href={clearHref}>Clear dates</Link>}
      </div>
    </form>
  );
}
