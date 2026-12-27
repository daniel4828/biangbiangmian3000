package eu.danielschreiber.biang

import org.junit.Assert.assertEquals
import org.junit.Test

class LookupTest {
    private val page = "https://${AppConfig.HOST}/translate?popup=1"
    private val link = "https://example.com/a#:~:text=%E8%B0%83"

    private fun check(expected: String, raw: CharSequence?) = assertEquals("$raw", expected, lookupText(raw))

    @Test
    fun emptyInput() {
        check("", null)
        check("", "")
        check("", " \n ")
    }

    @Test
    fun plainTextIsOnlyTrimmed() {
        check("调整", "  调整\n")
        check("\"调整\"", "\"调整\"")
        check("“调整”", " “调整” ")
    }

    @Test
    fun sharedSelectionLosesLinkAndQuotes() {
        check("调整", "\"调整\"\n $link")
        check("调整", "\"调整\" $link")
        check("调整", "“调整”\n$link")
        check("调整", "“调整” $link")
        check("调整", "调整 http://example.com/")
    }

    @Test
    fun onlyALinkIsNothingToLookUp() {
        check("", link)
        check("", "  http://example.com/  ")
    }

    @Test
    fun linkInTheMiddleStays() {
        check("看 https://example.com/ 这个", "看 https://example.com/ 这个")
    }

    @Test
    fun textGoesIntoTheFragment() {
        assertEquals("$page#q=%E8%B0%83%E6%95%B4", lookupUrl("调整"))
        assertEquals("$page#q=a%20b%26c%23d%2Be", lookupUrl("a b&c#d+e"))
    }

    @Test
    fun noFragmentWithoutText() {
        assertEquals(page, lookupUrl(""))
    }

    @Test
    fun lookupStaysInApp() {
        assertEquals(LinkAction.IN_APP, classify(lookupUrl("a b&c")))
    }

    @Test
    fun sheetFollowsThePageWithinLimits() {
        assertEquals(600, sheetHeight(1000, null))
        assertEquals(450, sheetHeight(1000, 450))
        assertEquals(300, sheetHeight(1000, 10))
        assertEquals(850, sheetHeight(1000, 5000))
    }
}
