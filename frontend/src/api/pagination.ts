import type { Page } from "@/types/api";

/** Sequentially loads every page of a paginated endpoint (bounded for safety). */
export async function fetchAllPages<T>(
  fetchPage: (page: number, pageSize: number) => Promise<Page<T>>,
  pageSize = 100,
  maxPages = 25,
): Promise<T[]> {
  const first = await fetchPage(1, pageSize);
  const items = [...first.items];
  const pages = Math.min(Math.ceil(first.total / pageSize), maxPages);
  for (let page = 2; page <= pages; page += 1) {
    const next = await fetchPage(page, pageSize);
    items.push(...next.items);
  }
  return items;
}
