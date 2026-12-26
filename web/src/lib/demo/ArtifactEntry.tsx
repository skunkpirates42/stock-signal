import { MAX_ARTIFACT_BYTES, type Artifact } from "@/lib/demo/contracts";
import { labelFromKey } from "@/lib/format";

export default function ArtifactEntry({ artifact, href }: { artifact: Artifact; href: string }) {
  const label = labelFromKey(artifact.kind);
  const tooLarge = artifact.byte_size > MAX_ARTIFACT_BYTES;
  return (
    <>
      {tooLarge ? <span>{label}</span> : <a href={href}>{label}</a>}
      <span className="note">
        {tooLarge && "Too large to open here (limit 1 MiB) · "}
        {artifact.mime_type} · {artifact.byte_size} bytes · SHA-256 {artifact.sha256}
      </span>
    </>
  );
}
