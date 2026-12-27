import researchStyles from "@/styles/research.module.css";
import ServerDataRefresh from "@/components/ServerDataRefresh";
import ResearchComparisonTable from "@/components/ResearchComparisonTable";
import { getResearchResults } from "@/lib/demo/server";
import { isOpaqueDemoId } from "@/lib/demo/contracts";
import { warningsBeyondScopeNote } from "@/lib/research";
import { buildComparisonTable } from "@/lib/research-comparison";
import { notFound } from "next/navigation";
import PageHeader from "@/components/PageHeader";
import ScopeNote from "@/components/ScopeNote";
import Page from "@/components/Page";
import Button from "@/components/Button";

export default async function ResearchPage({
  searchParams,
}: {
  searchParams: Promise<{ cursor?: string }>;
}) {
  const { cursor } = await searchParams;
  if (cursor !== undefined && !isOpaqueDemoId(cursor)) notFound();
  let page;
  try {
    page = await getResearchResults(cursor);
  } catch (error) {
    // The index was replaced since this address was opened.
    if (error instanceof Error && error.name === "DemoNotFound") notFound();
    throw error;
  }
  const { data, warnings } = page;
  const table = buildComparisonTable(data.results, data.policies);
  const nextCursor = data.next_cursor && isOpaqueDemoId(data.next_cursor) ? data.next_cursor : null;
  const partial = cursor !== undefined || nextCursor !== null;

  return (
    <Page>
      <ServerDataRefresh />
      <PageHeader
        eyebrow="Saved-source catalog"
        title="Research"
        aside={<span className="micro">{data.results.length} results on this page</span>}
      />
      <ScopeNote>
        Saved research results, read-only. Nothing here runs a replay or a trade, and none of it
        shows a strategy is profitable.
      </ScopeNote>
      {warningsBeyondScopeNote(warnings).map((warning) => (
        <p className={researchStyles["research-warning"]} key={warning}>
          {warning}
        </p>
      ))}
      {data.results.length > 0 && <ResearchComparisonTable table={table} partial={partial} />}
      {data.results.length === 0 && <ScopeNote>No saved results yet.</ScopeNote>}
      {partial && (
        <nav className={researchStyles["research-pagination"]} aria-label="Research catalog pages">
          <p className="note">
            This table compares the results on this page only. More saved results are on{" "}
            {nextCursor === null ? "earlier pages" : "the next page"}.
          </p>
          {cursor !== undefined && <Button href="/research">First saved results</Button>}
          {nextCursor && (
            <Button href={`/research?cursor=${encodeURIComponent(nextCursor)}`}>
              Next saved results
            </Button>
          )}
        </nav>
      )}
    </Page>
  );
}
