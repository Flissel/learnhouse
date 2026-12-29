/** The hosts a markdown lesson may be loaded from; the editor names them too. */
const RAW_HOSTS: ReadonlySet<string> = new Set(['raw.githubusercontent.com', 'gitlab.com', 'bitbucket.org'])

/** From a file's page to its raw form, per host. */
const FILE_PAGES: ReadonlyArray<readonly [RegExp, string]> = [
  [/^https?:\/\/github\.com\/([^/]+)\/([^/]+)\/blob\/(.+)$/, 'https://raw.githubusercontent.com/$1/$2/$3'],
  [/^https?:\/\/gitlab\.com\/(.+)\/-\/blob\/(.+)$/, 'https://gitlab.com/$1/-/raw/$2'],
  [/^https?:\/\/bitbucket\.org\/([^/]+\/[^/]+)\/src\/(.+)$/, 'https://bitbucket.org/$1/raw/$2'],
]

export const MARKDOWN_SOURCE_ERROR = 'Markdown can only be loaded from GitHub, GitLab or Bitbucket'

/** Where to load a lesson's markdown from, or `null` if the address is on none of the known hosts. */
export function markdownSourceUrl(address: string): string | null {
  const trimmed = address.trim()
  const page = FILE_PAGES.find(([pattern]) => pattern.test(trimmed))
  let url: URL
  try {
    url = new URL(page ? trimmed.replace(page[0], page[1]) : trimmed)
  } catch {
    return null
  }
  const plain = url.protocol === 'https:' && !url.port && !url.username && !url.password
  return plain && RAW_HOSTS.has(url.hostname) ? url.href : null
}
