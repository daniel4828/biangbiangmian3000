package eu.danielschreiber.biang

import java.net.URI
import java.net.URISyntaxException

/** Where a link goes: stays in the WebView, opens in another app, or is dropped. */
enum class LinkAction { IN_APP, EXTERNAL, BLOCK }

private val EXTERNAL_SCHEMES = setOf("mailto", "tel", "sms", "geo", "spotify", "market")

fun classify(url: String): LinkAction {
    val uri = try {
        URI(url)
    } catch (e: URISyntaxException) {
        return classifyUnparsable(url)
    }
    val scheme = uri.scheme?.lowercase() ?: return LinkAction.BLOCK
    return when (scheme) {
        "https" -> if (AppConfig.HOST.equals(uri.host, ignoreCase = true)) LinkAction.IN_APP else LinkAction.EXTERNAL
        "http" -> LinkAction.EXTERNAL
        "about", "blob", "data" -> LinkAction.IN_APP
        in EXTERNAL_SCHEMES -> LinkAction.EXTERNAL
        else -> LinkAction.BLOCK
    }
}

// Web links often carry characters java.net.URI rejects (spaces, |, {}).
private fun classifyUnparsable(url: String): LinkAction {
    val https = url.startsWith("https://", ignoreCase = true)
    if (!https && !url.startsWith("http://", ignoreCase = true)) return LinkAction.BLOCK
    val authority = url.substringAfter("://").takeWhile { it != '/' && it != '?' && it != '#' }
    return if (https && authority == AppConfig.HOST) LinkAction.IN_APP else LinkAction.EXTERNAL
}

/** A real page of our server (not about:/blob:/data:). */
fun isOwnPage(url: String?): Boolean =
    url != null && url.startsWith("https://") && classify(url) == LinkAction.IN_APP
