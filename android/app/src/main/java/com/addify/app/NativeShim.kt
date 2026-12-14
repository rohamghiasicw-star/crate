package com.addify.app

import org.json.JSONObject

/* crate.html talks to the iOS shell through window.ADDIFY_NATIVE and
   window.webkit.messageHandlers.<name>.postMessage(...). The page is the live iPhone page and is
   not changed for Android, so this script gives it the same two things on Android:

   - window.ADDIFY_NATIVE = {platform:'android', version, share:true, igfetch, store}. igfetch: this
     build can read a public Instagram reel on the phone (InstagramFetch.kt, the 'addifyIG' handler);
     the page uses it only when the engine also says so (crate.html pfOK). No `shazamkit` key:
     ShazamKit is Apple's, so the page never offers this phone Shazam probes and the engine answers
     them itself (crate.html kitOK). No `launch` key either, as on iOS build 34.
   - push: this build can arm one notification for a long hunt the user leaves (Push.kt, 'addifyPush');
     only in a build with a Firebase config.
   - window.webkit.messageHandlers.{addify, addifyStore, addifyIG, addifyPush, exportFinds, openSettings}, each with a
     postMessage that forwards to the native object `addifyAndroid` (WebViewCompat
     addWebMessageListener, origin-locked to the engine). Handlers that answer on iOS
     (WKScriptMessageHandlerWithReply) return a Promise here too, resolved with the value or
     rejected with an Error whose message is the native error string ("not the engine page",
     "bad op", ...), which is what the page reads.

   Then, once the DOM exists, the same theme and screen reporters iOS injects at document end
   (EngineWebView.swift themeScript and screenScript), unchanged except that they run on
   DOMContentLoaded. */
object NativeShim {
    fun script(version: String, store: Boolean): String {
        val v = JSONObject.quote(version)
        val st = if (store) 1 else 0
        // PUSH: advertised only when this build carries a Firebase config (BuildConfig.PUSH_ENABLED)
        val push = if (AddifyPush.enabled) "push:${AddifyPush.PROTOCOL}, " else ""
        return """
(function(){
  if (window.__addifyShim) return; window.__addifyShim = true;
  var A = window.addifyAndroid; if (!A) return;
  window.ADDIFY_NATIVE = {platform:'android', version:$v, share:true, igfetch:${InstagramFetch.PROTOCOL}, ${push}store:$st};
  var seq = 0, waiting = {};
  A.addEventListener('message', function(ev){
    var m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    var w = m && waiting[m.id]; if (!w) return; delete waiting[m.id];
    if (m.error != null) w.no(new Error(String(m.error))); else w.ok(m.value);
  });
  function handler(name, answers){
    return {postMessage: function(body){
      var id = ++seq, msg;
      try { msg = JSON.stringify({h:name, id:id, body:(body === undefined ? null : body)}); }
      catch (e) { if (answers) return Promise.reject(new Error('bad message')); return; }
      if (!answers) { try { A.postMessage(msg); } catch (e) {} return; }
      return new Promise(function(ok, no){
        waiting[id] = {ok:ok, no:no};
        try { A.postMessage(msg); } catch (e) { delete waiting[id]; no(e); }
      });
    }};
  }
  window.webkit = window.webkit || {};
  window.webkit.messageHandlers = {
    addify: handler('addify', false),
    addifyStore: handler('addifyStore', true),
    addifyIG: handler('addifyIG', true),
    addifyPush: handler('addifyPush', true),
    exportFinds: handler('exportFinds', true),
    openSettings: handler('openSettings', true)
  };
  function atEnd(){ ${THEME_SCRIPT} ${SCREEN_SCRIPT} }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', atEnd, {once:true});
  else atEnd();
})();
"""
    }

    /* Copied from EngineWebView.swift themeScript. */
    private const val THEME_SCRIPT =
        "(function(){var w=window.webkit,h=w&&w.messageHandlers&&w.messageHandlers.addify,r=document.documentElement;" +
        "if(!h||!r)return;var last='';function send(){var t=r.getAttribute('data-theme')==='light'?'light':'dark';" +
        "if(t===last)return;last=t;try{h.postMessage({type:'theme',theme:t});}catch(e){}}send();" +
        "try{new MutationObserver(send).observe(r,{attributes:true,attributeFilter:['data-theme']});}catch(e){}})();"

    /* Copied from EngineWebView.swift screenScript. */
    private const val SCREEN_SCRIPT =
        "(function(){var w=window.webkit,h=w&&w.messageHandlers&&w.messageHandlers.addify," +
        "a=document.getElementById('app');if(!h||!a)return;var last=a.getAttribute('data-state');" +
        "try{new MutationObserver(function(){var s=a.getAttribute('data-state');if(s===last&&s!=='scanning')return;" +
        "var f=last;last=s;try{h.postMessage({type:'screen',from:f,to:s});}catch(e){}})" +
        ".observe(a,{attributes:true,attributeFilter:['data-state']});}catch(e){}" +
        "var pw=false;function paywall(){var p=document.getElementById('paywall'),o=!!p&&!p.hidden;if(o===pw)return;pw=o;" +
        "if(o)try{h.postMessage({type:'screen',from:a.getAttribute('data-state'),to:'paywall'});}catch(e){}}" +
        "try{new MutationObserver(paywall).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden']});}catch(e){}" +
        "paywall();})();"

    /* Native to page, the same calls EngineBridge.swift makes with evaluateJavaScript. */

    /* flushPending: true when run() started or queued the scan, 'over' when it handled the link
       some other way (paywall at 0 free scans, "not a clip"), false when it could not take it. */
    fun runScan(link: String): String {
        val j = JSONObject.quote(link)
        return "(function(){try{if(typeof run!=='function'||window.busy)return false;run($j);" +
            "return window.busy===true||window.RUN_GATE===true?true:'over';}catch(e){return false;}})()"
    }

    fun notAClip(link: String): String =
        "window.addifyNotAClip && window.addifyNotAClip(${JSONObject.quote(link)})"

    /* The system back button, asked of the page first. 'page' when the page took it: an open paywall
       closes (closePaywall), an open player closes (its own close button), and a scan, a result, Listen or
       another tab go back to Home the way the page's back chevron does (backHandler, else goHome). On Home
       with nothing open it answers 'none' and the app goes back in history or leaves. */
    const val BACK =
        "(function(){try{var p=document.getElementById('paywall');" +
        "if(p&&!p.hidden&&typeof closePaywall==='function'){closePaywall();return 'page';}" +
        "var pl=document.getElementById('player'),px=document.getElementById('playerx');" +
        "if(pl&&!pl.hidden&&px){px.click();return 'page';}" +
        "var a=document.getElementById('app'),s=a&&a.getAttribute('data-state');" +
        "if(s&&s!=='idle'){if((s==='scanning'||s==='locked'||s==='listening')&&typeof backHandler==='function')backHandler();" +
        "else if(typeof goHome==='function')goHome();else return 'none';return 'page';}" +
        "}catch(e){}return 'none';})()"

    const val ENTITLEMENTS_EVENT ="window.dispatchEvent(new CustomEvent('addify:entitlements'))"
}
