# Red Hat knowledge base

Most solutions and articles on the Red Hat Customer Portal need a login, and the portal
has no public bulk export. Two ways to get them into lorekeeper:

## Saved articles (recommended)

Save the articles you rely on, as HTML ("Save page as… › Web page, HTML only") or PDF, into a
folder:

```yaml
- name: redhat-kb
  type: dir
  path: ~/Documents/redhat-kb
  tags: [redhat]
```

HTML is converted to text with headings and code blocks kept; menus, headers, footers and
scripts are dropped, and the article body (`<main>` / `<article>`) is preferred. PDFs need
`pip install 'lorekeeper[pdf]'` (the container has it).

## Fetch by URL

List article URLs (or a sitemap) and pass your portal session cookie from an environment
variable:

```yaml
- name: redhat-kb-web
  type: web
  urls:
    - https://access.redhat.com/solutions/6984045
    - https://access.redhat.com/articles/4217411
  headers:
    Cookie: ${REDHAT_COOKIE}
  delay: 1          # seconds between requests
  max_pages: 200
  tags: [redhat]
```

Copy the `Cookie` request header from your browser's developer tools while logged in. It
expires; a `401`/`403` in the index log means it is time for a new one. Keep it out of the
config file: use the environment, or a Podman secret (see [systemd](../deploy/systemd.md)).

`type: web` works for any site: product docs, wikis, a `sitemap:` of an internal Confluence
export, and so on. It fetches the listed pages; it does not crawl links.
