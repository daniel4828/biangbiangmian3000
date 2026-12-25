package eu.danielschreiber.biang

import java.net.URLEncoder

private val ONLY_URL = Regex("https?://\\S+", RegexOption.IGNORE_CASE)
private val TRAILING_URL = Regex("\\s+https?://\\S+$", RegexOption.IGNORE_CASE)

/** The text to look up from a selection or a share; "" if there is nothing to look up. */
fun lookupText(raw: CharSequence?): String {
    val text = raw?.toString()?.trim().orEmpty()
    if (ONLY_URL.matches(text)) return ""
    val url = TRAILING_URL.find(text) ?: return text
    // Chrome shares a selection as "text" followed by a link to the highlighted spot.
    val rest = text.substring(0, url.range.first).trim()
    val quoted = rest.length >= 2 &&
        ((rest.first() == '"' && rest.last() == '"') || (rest.first() == '“' && rest.last() == '”'))
    return if (quoted) rest.substring(1, rest.length - 1).trim() else rest
}

/**
 * The compact dictionary page. The text goes in the fragment, not in a query
 * parameter, so what was selected never reaches the server's access log.
 */
fun lookupUrl(text: String): String {
    val page = "${AppConfig.HOME}dict?popup=1"
    if (text.isEmpty()) return page
    return "$page#q=" + URLEncoder.encode(text, "UTF-8").replace("+", "%20")
}
