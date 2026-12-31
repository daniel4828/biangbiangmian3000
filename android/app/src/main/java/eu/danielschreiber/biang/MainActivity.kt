package eu.danielschreiber.biang

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.drawable.Drawable
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Message
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.CookieManager
import android.webkit.JsPromptResult
import android.webkit.JsResult
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.view.animation.AccelerateInterpolator
import android.view.animation.DecelerateInterpolator
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import java.lang.ref.WeakReference

class MainActivity : Activity() {
    private lateinit var root: FrameLayout
    private lateinit var refresh: SwipeRefreshLayout
    private lateinit var webView: WebView
    private lateinit var errorPanel: LinearLayout
    private lateinit var errorMessage: TextView
    private lateinit var retryButton: Button

    /** False already while the error panel fades out. */
    private var errorShown = false

    /** Set by the page script on every touch; true for pages without the script. */
    var pullAllowed = true

    private var failed = false
    private var webViewGone = false

    // Behind the system bars: page colour, and at the bottom the colour of the page's lower edge.
    private val pageColor = Paint()
    private val bottomColor = Paint()
    private val bars = object : Drawable() {
        override fun draw(canvas: Canvas) {
            canvas.drawRect(bounds, pageColor)
            val edge = (bounds.bottom - root.paddingBottom).toFloat()
            canvas.drawRect(0f, edge, bounds.right.toFloat(), bounds.bottom.toFloat(), bottomColor)
        }

        override fun setAlpha(alpha: Int) = Unit
        override fun setColorFilter(filter: ColorFilter?) = Unit

        @Deprecated("Deprecated in Java")
        override fun getOpacity() = PixelFormat.OPAQUE
    }
    private var popup: WebView? = null
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        // The page is simply loaded again; saved state is ignored.
        super.onCreate(null)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.setDecorFitsSystemWindows(false)
        }
        buildViews()
        setContentView(root)
        window.isNavigationBarContrastEnforced = false
        val background = getColor(R.color.app_background)
        applyBarColors(background, background)
        live = WeakReference(this)
        Notifications.createChannels(this)
        ReminderJob.schedule(this)
        webView.loadUrl(AppConfig.HOME)
    }

    private fun buildViews() {
        val background = getColor(R.color.app_background)
        root = FrameLayout(this)
        root.background = bars
        root.setOnApplyWindowInsetsListener { view, insets ->
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val edges = insets.getInsets(
                    WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or
                        WindowInsets.Type.ime(),
                )
                view.setPadding(edges.left, edges.top, edges.right, edges.bottom)
                WindowInsets.CONSUMED
            } else {
                @Suppress("DEPRECATION")
                view.setPadding(
                    insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight, insets.systemWindowInsetBottom,
                )
                @Suppress("DEPRECATION")
                insets.consumeSystemWindowInsets()
            }
        }

        webView = WebView(this)
        setUpWebView()

        refresh = SwipeRefreshLayout(this)
        refresh.addView(webView, ViewGroup.LayoutParams(MATCH, MATCH))
        refresh.setOnChildScrollUpCallback { _, _ -> !pullAllowed || webView.scrollY > 0 }
        refresh.setOnRefreshListener { reload() }
        root.addView(refresh, FrameLayout.LayoutParams(MATCH, MATCH))

        val padding = (32 * resources.displayMetrics.density).toInt()
        val title = TextView(this)
        title.setText(R.string.error_title)
        title.textSize = 20f
        title.gravity = Gravity.CENTER
        errorMessage = TextView(this)
        errorMessage.gravity = Gravity.CENTER
        errorMessage.setPadding(0, padding / 2, 0, padding / 2)
        retryButton = Button(this)
        retryButton.setText(R.string.error_retry)
        retryButton.setOnClickListener { reload() }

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
        root.addView(errorPanel, FrameLayout.LayoutParams(MATCH, MATCH))
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setUpWebView() {
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            setSupportMultipleWindows(true)
            allowFileAccess = false
            allowContentAccess = false
            textZoom = 100
            builtInZoomControls = false
            userAgentString = "$userAgentString BiangApp-Android/${BuildConfig.VERSION_NAME}"
        }
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false)
        webView.setBackgroundColor(getColor(R.color.app_background))
        webView.addJavascriptInterface(NativeBridge(this), "BiangNative")
        webView.webViewClient = client
        webView.webChromeClient = chrome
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
            pullAllowed = true
        }

        override fun onPageFinished(view: WebView, url: String) {
            refresh.isRefreshing = false
            if (!failed) hideError()
            view.evaluateJavascript(PAGE_SCRIPT, null)
            if (!failed) askForNotifications(url)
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
            PlaybackService.reportPlaying(false)
            refresh.removeView(view)
            view.destroy()
            recreate()
            return true
        }
    }

    private fun showError(message: String) {
        failed = true
        refresh.isRefreshing = false
        errorMessage.text = message
        if (errorShown) return
        errorShown = true
        errorPanel.animate().cancel()
        if (errorPanel.visibility != View.VISIBLE) {
            errorPanel.alpha = 0f
            errorPanel.visibility = View.VISIBLE
        }
        errorPanel.isClickable = true
        retryButton.isClickable = true
        errorPanel.animate().alpha(1f).setDuration(200).setInterpolator(DecelerateInterpolator())
    }

    private fun hideError() {
        if (!errorShown) return
        errorShown = false
        // Touches go to the page below while fading out.
        errorPanel.isClickable = false
        retryButton.isClickable = false
        errorPanel.animate().cancel()
        errorPanel.animate().alpha(0f).setDuration(150).setInterpolator(AccelerateInterpolator())
            // Checked again: a pending end action can carry over to the next animation.
            .withEndAction { if (!errorShown) errorPanel.visibility = View.GONE }
    }

    private fun reload() {
        if (webViewGone) return
        if (isOwnPage(webView.url)) webView.reload() else webView.loadUrl(AppConfig.HOME)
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

    // ---- dialogs, new windows, file chooser ------------------------------------

    private val chrome = object : WebChromeClient() {
        override fun onJsAlert(view: WebView, url: String, message: String, result: JsResult): Boolean {
            showJsDialog(message, result, withCancel = false)
            return true
        }

        override fun onJsConfirm(view: WebView, url: String, message: String, result: JsResult): Boolean {
            showJsDialog(message, result, withCancel = true)
            return true
        }

        override fun onJsPrompt(
            view: WebView,
            url: String,
            message: String,
            defaultValue: String?,
            result: JsPromptResult,
        ): Boolean {
            val input = EditText(this@MainActivity)
            input.setText(defaultValue.orEmpty())
            showJsDialog(message, result, withCancel = true, input = input)
            return true
        }

        override fun onCreateWindow(
            view: WebView,
            isDialog: Boolean,
            isUserGesture: Boolean,
            resultMsg: Message,
        ): Boolean {
            // A throwaway WebView only to learn the URL of the new window.
            closePopup()
            val temp = WebView(this@MainActivity)
            temp.webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    val url = request.url.toString()
                    when (classify(url)) {
                        LinkAction.IN_APP -> if (!url.startsWith("about:")) webView.loadUrl(url)
                        LinkAction.EXTERNAL -> openExternal(url)
                        LinkAction.BLOCK -> Unit
                    }
                    view.post { if (popup === view) closePopup() }
                    return true
                }

                override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail) = true
            }
            popup = temp
            (resultMsg.obj as WebView.WebViewTransport).webView = temp
            resultMsg.sendToTarget()
            return true
        }

        override fun onShowFileChooser(
            webView: WebView,
            filePathCallback: ValueCallback<Array<Uri>>,
            fileChooserParams: FileChooserParams,
        ): Boolean {
            fileCallback?.onReceiveValue(null)
            fileCallback = filePathCallback
            // YAML files often have no known MIME type, so allow every type.
            val intent = fileChooserParams.createIntent().setType("*/*")
            intent.removeExtra(Intent.EXTRA_MIME_TYPES)
            try {
                startActivityForResult(intent, REQUEST_FILE)
            } catch (e: ActivityNotFoundException) {
                fileCallback = null
                filePathCallback.onReceiveValue(null)
                Toast.makeText(this@MainActivity, R.string.error_no_picker, Toast.LENGTH_SHORT).show()
            }
            return true
        }
    }

    // Answers the JsResult exactly once on every path.
    private fun showJsDialog(message: String, result: JsResult, withCancel: Boolean, input: EditText? = null) {
        if (isFinishing) {
            result.cancel()
            return
        }
        var answered = false
        val builder = AlertDialog.Builder(this)
            .setMessage(message)
            .setPositiveButton(R.string.dialog_ok) { _, _ ->
                answered = true
                if (result is JsPromptResult && input != null) {
                    result.confirm(input.text.toString())
                } else {
                    result.confirm()
                }
            }
            .setOnDismissListener { if (!answered) result.cancel() }
        if (withCancel) builder.setNegativeButton(R.string.dialog_cancel, null)
        if (input != null) builder.setView(input)
        builder.show()
    }

    private fun closePopup() {
        popup?.destroy()
        popup = null
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != REQUEST_FILE) return
        fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
        fileCallback = null
    }

    // ---- system bars, notifications, audio ---------------------------------------

    fun setBarColors(top: String, bottom: String) {
        if (!HEX_COLOR.matches(top) || !HEX_COLOR.matches(bottom)) return
        applyBarColors(Color.parseColor(top), Color.parseColor(bottom))
    }

    private fun applyBarColors(top: Int, bottom: Int) {
        pageColor.color = top
        bottomColor.color = bottom
        bars.invalidateSelf()
        val lightTop = Color.luminance(top) > 0.5f
        val lightBottom = Color.luminance(bottom) > 0.5f
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val status = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
            val navigation = WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(
                (if (lightTop) status else 0) or (if (lightBottom) navigation else 0),
                status or navigation,
            )
        } else {
            val status = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
            val navigation = View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
            @Suppress("DEPRECATION")
            val flags = window.decorView.systemUiVisibility and (status or navigation).inv()
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility =
                flags or (if (lightTop) status else 0) or (if (lightBottom) navigation else 0)
        }
    }

    // Once, after the first page behind the login.
    private fun askForNotifications(url: String) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        if (!isOwnPage(url) || Uri.parse(url).path.orEmpty().startsWith("/login")) return
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) return
        val prefs = getSharedPreferences("app", MODE_PRIVATE)
        if (prefs.getBoolean("asked_notifications", false)) return
        prefs.edit().putBoolean("asked_notifications", true).apply()
        requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_NOTIFICATIONS)
    }

    // ---- lifecycle ---------------------------------------------------------------

    override fun onStart() {
        super.onStart()
        visible = true
        Notifications.cancel(this)
        // Retry by itself when the network comes back.
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                runOnUiThread { if (errorShown) reload() }
            }
        }
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(callback)
        networkCallback = callback
    }

    override fun onResume() {
        super.onResume()
        PlaybackService.stop()
    }

    override fun onPause() {
        CookieManager.getInstance().flush()
        // Never webView.onPause()/pauseTimers(): audio must go on with the screen locked.
        if (PlaybackService.playingOrInGap) PlaybackService.start(this)
        super.onPause()
    }

    override fun onStop() {
        visible = false
        DueAlarm.sync(this)
        networkCallback?.let { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(it) }
        networkCallback = null
        super.onStop()
    }

    override fun onDestroy() {
        PlaybackService.stop()
        closePopup()
        if (!webViewGone) {
            webViewGone = true
            PlaybackService.reportPlaying(false)
            refresh.removeView(webView)
            webView.destroy()
        }
        super.onDestroy()
    }

    @SuppressLint("MissingSuperCall")
    @Suppress("OVERRIDE_DEPRECATION", "DEPRECATION")
    override fun onBackPressed() {
        if (!webViewGone && webView.canGoBack()) webView.goBack() else moveTaskToBack(true)
    }

    companion object {
        private const val MATCH = ViewGroup.LayoutParams.MATCH_PARENT
        private const val WRAP = ViewGroup.LayoutParams.WRAP_CONTENT
        private const val REQUEST_FILE = 1
        private const val REQUEST_NOTIFICATIONS = 2
        private val HEX_COLOR = Regex("#[0-9a-fA-F]{6}")

        /** True between onStart and onStop; read by the reminder job. */
        @Volatile
        var visible = false

        /** The page shows a review card; set by the page. */
        @Volatile
        var reviewing = false

        /** No "cards are ready" message while the user is reviewing anyway. */
        val reviewingNow get() = visible && reviewing

        private var live: WeakReference<MainActivity>? = null

        fun pauseAudio() {
            val activity = live?.get() ?: return
            if (activity.webViewGone) return
            activity.webView.evaluateJavascript("window.__biangAudio && window.__biangAudio.pause()", null)
        }
    }
}
