package eu.danielschreiber.biang

import org.junit.Assert.assertEquals
import org.junit.Test

class LinksTest {
    private val host = AppConfig.HOST

    private fun check(expected: LinkAction, url: String) = assertEquals(url, expected, classify(url))

    @Test
    fun ownHostStaysInApp() {
        check(LinkAction.IN_APP, AppConfig.HOME)
        check(LinkAction.IN_APP, "https://$host/dict?q=a#b")
        check(LinkAction.IN_APP, "https://$host/a b")
        check(LinkAction.IN_APP, "about:blank")
    }

    @Test
    fun otherSitesOpenOutside() {
        check(LinkAction.EXTERNAL, "https://example.com/")
        check(LinkAction.EXTERNAL, "http://$host/")
        check(LinkAction.EXTERNAL, "https://example.com/a b")
        check(LinkAction.EXTERNAL, "mailto:someone@example.com")
    }

    @Test
    fun lookalikesAreNotOwnHost() {
        check(LinkAction.EXTERNAL, "https://$host.evil.com/")
        check(LinkAction.EXTERNAL, "https://evil.com/@$host")
        check(LinkAction.EXTERNAL, "https://$host@evil.com/")
        check(LinkAction.EXTERNAL, "https://evil.com\\@$host/")
    }

    @Test
    fun dangerousOrUnparsableIsBlocked() {
        check(LinkAction.BLOCK, "intent://x#Intent;scheme=https;end")
        check(LinkAction.BLOCK, "file:///etc/hosts")
        check(LinkAction.BLOCK, "content://x/y")
        check(LinkAction.BLOCK, "javascript:alert(1)")
        check(LinkAction.BLOCK, "not a url")
        check(LinkAction.BLOCK, "")
    }
}
