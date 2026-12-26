import ScopeNote from "@/components/ScopeNote";
import Page from "@/components/Page";
import Button from "@/components/Button";

export default function NotFound() {
  return (
    <Page>
      <h1>Page not found</h1>
      <ScopeNote>The dashboard has nothing at this address.</ScopeNote>
      <Button href="/">Back to overview</Button>
    </Page>
  );
}
