export interface DocPageDef {
  src: string;
  slug: string;
  nav: string;
  order: number;
}

export interface NavItem {
  label: string;
  href: string;
}

export declare const SITE_ORIGIN: string;
export declare const SITE_BASE: string;
export declare const SITE_BASE_SLASH: string;
export declare const REPO_SLUG: string;
export declare const REPO_URL: string;
export declare const REPO_BLOB_MAIN: string;
export declare const DEMO_ROUTE: string;
export declare const DEMO_APP_REL: string;
export declare const SHEETS: number;
export declare const DOC_PAGES: readonly DocPageDef[];
export declare const DOC_SLUGS: readonly string[];
export declare const DOC_SLUG_BY_SRC: Record<string, string>;
export declare const NAV_ITEMS: readonly NavItem[];
export declare const OG_PAGES: Record<string, readonly [string, string]>;
export declare function docHref(slug: string): string;
