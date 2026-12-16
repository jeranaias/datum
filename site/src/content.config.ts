import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';
import { fileURLToPath } from 'node:url';
import { DOC_SLUGS } from './site-config.mjs';

const docs = defineCollection({
  loader: glob({
    pattern: DOC_SLUGS.map((slug) => `${slug}.md`),
    base: fileURLToPath(new URL('./content/docs', import.meta.url)),
  }),
  schema: z
    .object({
      title: z.string().min(1),
      nav: z.string().min(1),
      description: z.string(),
      order: z.coerce.number().int().min(1),
      source: z
        .string()
        .regex(/^(docs|examples)\/[\w./-]+\.md$/, 'source must be a repo-relative markdown path')
        .refine((v) => !v.includes('..'), 'parent path traversal is disallowed'),
    })
    .strict(),
});

export const collections = { docs };
