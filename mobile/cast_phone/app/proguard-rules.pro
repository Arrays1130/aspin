# CAST Phone — keep WebView / SSL helpers readable in stack traces.
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}
