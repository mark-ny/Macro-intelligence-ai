/** Browser-side range query: never send the password or complete hash. */
export function passwordPolicy(password) {
  if ([...password].length < 12) return "Use at least 12 characters.";
  if (new TextEncoder().encode(password).length > 72) return "Use at most 72 UTF-8 bytes.";
  return null;
}

export async function hasKnownExposure(password, fetcher = fetch) {
  const digest = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(password));
  const hash = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("").toUpperCase();
  const response = await fetcher("https://api.pwnedpasswords.com/range/" + hash.slice(0, 5), {
    headers: {"Add-Padding": "true"}, cache: "no-store", referrerPolicy: "no-referrer",
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) throw new Error("Password exposure check unavailable");
  const body = await response.text();
  if (body.length > 300000) throw new Error("Invalid password exposure response");
  const lines = body.trim().split(/\r?\n/);
  if (!lines.length || lines.some(line => !/^[A-F0-9]{35}:\d+$/.test(line.trim()))) {
    throw new Error("Invalid password exposure response");
  }
  return lines.some(line => {
    const [suffix,count] = line.trim().split(":");
    return suffix === hash.slice(5) && Number(count) > 0;
  });
}
