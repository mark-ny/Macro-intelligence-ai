export function passwordPolicy(password: string): string | null;
export function hasKnownExposure(password: string, fetcher?: typeof fetch): Promise<boolean>;
