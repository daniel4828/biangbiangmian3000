package eu.danielschreiber.biang

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Outline
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewOutlineProvider
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.animation.AccelerateInterpolator
import android.view.animation.DecelerateInterpolator
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast

/** A bottom sheet over the current app with the translate page, for selected or shared text. */
class LookupActivity : Activity() {
    private lateinit var root: FrameLayout
    private lateinit var scrim: View
    private lateinit var panel: FrameLayout
    private lateinit var webView: WebView
    private lateinit var errorPanel: LinearLayout
    private lateinit var errorMessage: TextView

    private var query = ""
    private var failed = false
    private var webViewGone = false
    private var entered = false
    private var closing = false
    private var contentHeight: Int? = null

    private var leftInset = 0
    private var topInset = 0
    private var rightInset = 0
    private var bottomInset = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        // The page is simply loaded again; saved state is ignored.
        super.onCreate(null)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.setDecorFitsSystemWindows(false)
        }
        query = lookupText(
            if (intent.action == Intent.ACTION_PROCESS_TEXT) {
                intent.getCharSequenceExtra(Intent.EXTRA_PROCESS_TEXT)
            } else {
                intent.getCharSequenceExtra(Intent.EXTRA_TEXT)
            },
        )
        // What the page will report for a word, so the sheet does not change right after opening.
        if (query.isNotEmpty()) contentHeight = dp(WORD_HEIGHT_DP)
        buildViews()
        setContentView(root)
        applyBarAppearance()
        webView.loadUrl(lookupUrl(query))
    }

    private fun buildViews() {
        val background = getColor(R.color.lookup_background)
        root = FrameLayout(this)
        root.setOnApplyWindowInsetsListener { view, insets ->
            val consumed = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val bars = insets.getInsets(
                    WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or
                        WindowInsets.Type.ime(),
                )
                leftInset = bars.left
                topInset = bars.top
                rightInset = bars.right
                bottomInset = bars.bottom
                WindowInsets.CONSUMED
            } else {
                @Suppress("DEPRECATION")
                leftInset = insets.systemWindowInsetLeft
                @Suppress("DEPRECATION")
                topInset = insets.systemWindowInsetTop
                @Suppress("DEPRECATION")
                rightInset = insets.systemWindowInsetRight
                @Suppress("DEPRECATION")
                bottomInset = insets.systemWindowInsetBottom
                @Suppress("DEPRECATION")
                insets.consumeSystemWindowInsets()
            }
            view.post { resizePanel() }
            consumed
        }
        // Posted: no new layout params while a layout is running.
        root.addOnLayoutChangeListener { view, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom ->
            if (right - left != oldRight - oldLeft || bottom - top != oldBottom - oldTop) {
                view.post { resizePanel() }
            }
        }

        scrim = View(this)
        scrim.setBackgroundColor(SCRIM_COLOR)
        scrim.alpha = 0f
        scrim.contentDescription = getString(R.string.lookup_close)
        scrim.setOnClickListener { close() }
        root.addView(scrim, FrameLayout.LayoutParams(MATCH, MATCH))

        // Only the top corners are round: the outline reaches below the panel.
        val radius = dp(20)
        panel = FrameLayout(this)
        panel.setBackgroundColor(background)
        panel.outlineProvider = object : ViewOutlineProvider() {
            override fun getOutline(view: View, outline: Outline) {
                outline.setRoundRect(0, 0, view.width, view.height + radius, radius.toFloat())
            }
        }
        panel.clipToOutline = true
        panel.isClickable = true // no touches through to the scrim
        panel.visibility = View.INVISIBLE
        root.addView(panel, FrameLayout.LayoutParams(MATCH, 0, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL))

        webView = WebView(this)
        setUpWebView()
        panel.addView(webView, FrameLayout.LayoutParams(MATCH, MATCH))

        val padding = dp(32)
        val title = TextView(this)
        title.setText(R.string.error_title)
        title.textSize = 20f
        title.gravity = Gravity.CENTER
        errorMessage = TextView(this)
        errorMessage.gravity = Gravity.CENTER
        errorMessage.setPadding(0, padding / 2, 0, padding / 2)
        val retryButton = Button(this)
        retryButton.setText(R.string.error_retry)
        retryButton.setOnClickListener { retry() }

        errorPanel = LinearLayout(this)
        errorPanel.orientation = LinearLayout.VERTICAL
        errorPanel.gravity = Gravity.CENTER
        errorPanel.setPadding(padding, padding, padding, padding)
        errorPanel.setBackgroundColor(background)
        errorPanel.isClickable = true // swallow touches meant for the page below
        errorPanel.visibility = View.GONE
        errorPanel.addView(title, LinearLayout.LayoutParams(WRAP, WRAP))
        errorPanel.addView(errorMessage, LinearLayout.LayoutParams(WRAP, WRAP))
        errorPanel.addView(retryButton, LinearLayout.LayoutParams(WRAP, WRAP))
        panel.addView(errorPanel, FrameLayout.LayoutParams(MATCH, MATCH))
    }

    /** window.BiangSheet. Calls arrive on a background thread. */
    private inner class SheetBridge {
        /** Height of the page in CSS pixels, which are dp here. */
        @JavascriptInterface
        fun fit(height: Int) {
            runOnUiThread {
                // A late report from the page that was just left.
                if (webViewGone || !isTranslatePage(webView.url)) return@runOnUiThread
                contentHeight = dp(height)
                resizePanel()
            }
        }
    }

    private fun isTranslatePage(url: String?) =
        url != null && isOwnPage(url) && Uri.parse(url).path == "/translate"

    private fun resizePanel() {
        val width = root.width
        val height = root.height
        if (width == 0 || height == 0) return
        val panelWidth = minOf(width - leftInset - rightInset, dp(640))
        val panelHeight = minOf(sheetHeight(height, contentHeight) + bottomInset, height - topInset)
        panel.setPadding(0, 0, 0, bottomInset)
        val params = panel.layoutParams as FrameLayout.LayoutParams
        val growth = panelHeight - params.height
        if (params.width != panelWidth || params.height != panelHeight ||
            params.leftMargin != leftInset || params.rightMargin != rightInset
        ) {
            params.width = panelWidth
            params.height = panelHeight
            params.leftMargin = leftInset
            params.rightMargin = rightInset
            panel.layoutParams = params
            // One layout pass, then only a slide; interrupts the slide before it.
            if (entered && !closing && growth > 0) {
                panel.translationY += growth
                panel.animate().translationY(0f).setDuration(250).setInterpolator(DecelerateInterpolator())
            }
        }
        if (entered || closing) return
        entered = true
        panel.translationY = panelHeight.toFloat()
        panel.visibility = View.VISIBLE
        panel.animate().translationY(0f).setDuration(250).setInterpolator(DecelerateInterpolator())
        scrim.animate().alpha(1f).setDuration(250).setInterpolator(DecelerateInterpolator())
    }

    private fun close() {
        if (closing) return
        closing = true
        scrim.animate().alpha(0f).setDuration(160).setInterpolator(AccelerateInterpolator())
        panel.animate().translationY(panel.height.toFloat()).setDuration(160)
            .setInterpolator(AccelerateInterpolator())
            .withEndAction {
                finish()
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    overrideActivityTransition(OVERRIDE_TRANSITION_CLOSE, 0, 0)
                } else {
                    @Suppress("DEPRECATION")
                    overridePendingTransition(0, 0)
                }
            }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setUpWebView() {
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = false
            allowContentAccess = false
            textZoom = 100
            builtInZoomControls = false
            userAgentString = "$userAgentString BiangApp-Android/${BuildConfig.VERSION_NAME}"
        }
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false)
        webView.setBackgroundColor(getColor(R.color.lookup_background))
        webView.addJavascriptInterface(SheetBridge(), "BiangSheet")
        webView.webViewClient = client
    }

    // ---- navigation ------------------------------------------------------------

    private val client = object : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (!request.isForMainFrame) return false
            val url = request.url.toString()
            return when (classify(url)) {
                LinkAction.IN_APP -> false
                LinkAction.EXTERNAL -> {
                    openExternal(url)
                    true
                }
                LinkAction.BLOCK -> true
            }
        }

        override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
            // A successful login always lands on the home page: go on to the lookup.
            if (isOwnPage(url) && Uri.parse(url).path.orEmpty().let { it == "" || it == "/" }) {
                view.loadUrl(lookupUrl(query))
            }
            if (!isTranslatePage(url)) {
                contentHeight = null
                resizePanel()
            }
        }

        override fun onPageFinished(view: WebView, url: String) {
            if (!failed) errorPanel.visibility = View.GONE
            // Reset here, not in onPageStarted: HTTP errors can arrive before that call.
            failed = false
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) showError(error.description.toString())
        }

        override fun onReceivedHttpError(
            view: WebView,
            request: WebResourceRequest,
            errorResponse: WebResourceResponse,
        ) {
            // Deploys restart the server, so 502/503 happen.
            if (request.isForMainFrame && errorResponse.statusCode >= 500) {
                showError(getString(R.string.error_server, errorResponse.statusCode))
            }
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            webViewGone = true
            panel.removeView(view)
            view.destroy()
            finish()
            return true
        }
    }

    private fun showError(message: String) {
        failed = true
        errorMessage.text = message
        errorPanel.visibility = View.VISIBLE
    }

    private fun retry() {
        if (webViewGone) return
        failed = false
        // loadUrl would not load again if only the fragment differed.
        if (isOwnPage(webView.url)) webView.reload() else webView.loadUrl(lookupUrl(query))
    }

    private fun openExternal(url: String) {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
            .addCategory(Intent.CATEGORY_BROWSABLE)
        try {
            startActivity(intent)
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, R.string.error_no_app, Toast.LENGTH_SHORT).show()
        }
    }

    // ---- system bars, lifecycle --------------------------------------------------

    // Light icons on the dimmed status bar; the navigation bar sits on the panel.
    private fun applyBarAppearance() {
        val light = Color.luminance(getColor(R.color.lookup_background)) > 0.5f
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or
                WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            val appearance = if (light) WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS else 0
            window.insetsController?.setSystemBarsAppearance(appearance, mask)
        } else {
            val mask = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
            @Suppress("DEPRECATION")
            val flags = window.decorView.systemUiVisibility and mask.inv()
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility =
                if (light) flags or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR else flags
        }
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    override fun onPause() {
        CookieManager.getInstance().flush()
        super.onPause()
    }

    override fun onDestroy() {
        if (!webViewGone) {
            webViewGone = true
            panel.removeView(webView)
            webView.destroy()
        }
        super.onDestroy()
    }

    @SuppressLint("MissingSuperCall")
    @Suppress("OVERRIDE_DEPRECATION", "DEPRECATION")
    override fun onBackPressed() {
        // From the dictionary back to the translation, otherwise out.
        val onDictionary = !webViewGone && Uri.parse(webView.url.orEmpty()).path == "/dict"
        if (onDictionary && webView.canGoBack()) webView.goBack() else close()
    }

    private companion object {
        const val MATCH = ViewGroup.LayoutParams.MATCH_PARENT
        const val WRAP = ViewGroup.LayoutParams.WRAP_CONTENT

        /** Black, about 45 % opaque. */
        const val SCRIM_COLOR = 0x73000000

        const val WORD_HEIGHT_DP = 265
    }
}
