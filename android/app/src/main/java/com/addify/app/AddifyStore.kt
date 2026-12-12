package com.addify.app

import android.app.Activity
import android.content.Context
import android.util.Log
import com.android.billingclient.api.AcknowledgePurchaseParams
import com.android.billingclient.api.BillingClient
import com.android.billingclient.api.BillingClient.BillingResponseCode
import com.android.billingclient.api.BillingClientStateListener
import com.android.billingclient.api.BillingFlowParams
import com.android.billingclient.api.BillingResult
import com.android.billingclient.api.PendingPurchasesParams
import com.android.billingclient.api.ProductDetails
import com.android.billingclient.api.Purchase
import com.android.billingclient.api.PurchasesUpdatedListener
import com.android.billingclient.api.QueryProductDetailsParams
import com.android.billingclient.api.QueryPurchasesParams
import com.android.billingclient.api.acknowledgePurchase
import com.android.billingclient.api.queryProductDetails
import com.android.billingclient.api.queryPurchasesAsync
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import kotlin.coroutines.resume

/* The addifyStore handler on Google Play Billing. Same ops and same answers as StoreKitHandler in
   ios/Addify/EngineWebView.swift, so crate.html's paywall works unchanged:

     {op:'status'}           -> {pro}
     {op:'products'}         -> [{id, name, price, amount, period, trial?, trialValue?, trialUnit?}]
                                price is Play's own formatted price, amount a number (the page works
                                out the yearly saving from it), period 'month' / 'year'. trial only when
                                Play returns a free-trial offer, which it does only for an eligible user.
     {op:'buy', id}          -> {pro, error}  error '' on success, else busy, not available,
                                cancelled, pending or failed
     {op:'restore'}          -> {pro, error}  '' when Play answered, 'failed' when it could not
     {op:'scans'[, set:n]}   -> {used}        the lifetime free-scan count
     anything else           -> error 'bad op'

   Prices always come from Play (Play Console), never from this file or the page.

   No Play here (an emulator without the Play Store, a phone with no Google account): Play's own
   answer BILLING_UNAVAILABLE is taken as a real answer. status says not Plus, products is empty (the
   page shows "Couldn't load prices right now."), buy and restore answer failed. Anything that may
   pass (the service restarting, a timeout) rejects the promise instead, and the page asks again
   (crate.html storeRefresh: an error is not an answer).

   Every purchase is acknowledged: Play refunds one left unacknowledged for three days. */
class AddifyStore(
    context: Context,
    private val scope: CoroutineScope,
    private val activity: () -> Activity?,
    private val onEntitlementsChanged: () -> Unit,
) : PurchasesUpdatedListener {

    companion object {
        private const val TAG = "AddifyStore"
        val PRODUCT_IDS = listOf("com.addify.app.unlimited.monthly", "com.addify.app.unlimited.yearly")
        /* Its own file, so Auto Backup can carry this one value and nothing else (res/xml backup rules). */
        const val SCANS_PREFS = "addify_scans"
        private const val KEY_SCANS = "lifetime"
        private const val CONNECT_TIMEOUT_MS = 8000L
    }

    /* Why a call could not reach Play. unavailable = Play said there is no billing on this device. */
    private class StoreDown(val unavailable: Boolean) : Exception()

    private val scansPrefs = context.applicationContext.getSharedPreferences(SCANS_PREFS, Context.MODE_PRIVATE)

    /* No enableAutoServiceReconnection: with it, a call on a phone without Play billing answers
       SERVICE_DISCONNECTED after its retries, which hides Play's real answer (BILLING_UNAVAILABLE).
       ready() connects before every call instead and sees that answer. */
    private val client: BillingClient = BillingClient.newBuilder(context.applicationContext)
        .setListener(this)
        .enablePendingPurchases(PendingPurchasesParams.newBuilder().enableOneTimeProducts().build())
        .build()

    private var connecting: CompletableDeferred<BillingResult>? = null
    private var details: Map<String, ProductDetails> = emptyMap()
    /* The purchase running now. A second buy while it runs answers 'busy' and starts nothing (as iOS). */
    private var purchasing: CompletableDeferred<Pair<Boolean, String>>? = null

    fun handle(body: JSONObject?, reply: (Any?, String?) -> Unit) {
        val op = body?.optString("op", "") ?: ""
        if (op == "scans") {
            /* The iOS build keeps this in the Keychain so a reinstall does not refill the free scans. Here it
               is app storage, which Android's Auto Backup restores on a reinstall when the user's backup is
               on (only this file is backed up). {op:'scans'} reads, {op:'scans', set:n} writes; the page
               keeps the higher of the two. */
            if (body != null && body.has("set")) {
                val n = body.optInt("set", -1)
                if (n >= 0) scansPrefs.edit().putInt(KEY_SCANS, n).apply()
            }
            reply(JSONObject().put("used", scansPrefs.getInt(KEY_SCANS, 0)), null)
            return
        }
        scope.launch {
            try {
                when (op) {
                    "status" -> reply(JSONObject().put("pro", isPro()), null)
                    "products" -> reply(products(), null)
                    "buy" -> {
                        val r = buy(body?.optString("id", "") ?: "")
                        reply(JSONObject().put("pro", r.first).put("error", r.second), null)
                    }
                    "restore" -> {
                        val r = restore()
                        reply(JSONObject().put("pro", r.first).put("error", r.second), null)
                    }
                    else -> reply(null, "bad op")
                }
            } catch (e: StoreDown) {
                when {
                    !e.unavailable -> reply(null, "store not reachable")
                    op == "status" -> reply(JSONObject().put("pro", false), null)
                    op == "products" -> reply(JSONArray(), null)
                    op == "buy" -> reply(JSONObject().put("pro", false).put("error", "not available"), null)
                    else -> reply(JSONObject().put("pro", false).put("error", "failed"), null)
                }
            } catch (e: Exception) {
                Log.w(TAG, "store op $op failed", e)
                reply(null, "failed")
            }
        }
    }

    // ---------- connection ----------

    private suspend fun ready() {
        if (client.isReady) return
        val wait = connecting ?: CompletableDeferred<BillingResult>().also { d ->
            connecting = d
            try {
                client.startConnection(object : BillingClientStateListener {
                    override fun onBillingSetupFinished(result: BillingResult) {
                        d.complete(result)
                    }
                    override fun onBillingServiceDisconnected() {
                        d.complete(BillingResult.newBuilder().setResponseCode(BillingResponseCode.SERVICE_DISCONNECTED).build())
                    }
                })
            } catch (e: Exception) {
                d.complete(BillingResult.newBuilder().setResponseCode(BillingResponseCode.ERROR).build())
            }
        }
        val result = withTimeoutOrNull(CONNECT_TIMEOUT_MS) { wait.await() }
        if (connecting === wait && wait.isCompleted) connecting = null
        if (result == null) {
            connecting = null
            Log.i(TAG, "billing setup: no answer in ${CONNECT_TIMEOUT_MS} ms")
            throw StoreDown(unavailable = false)
        }
        Log.i(TAG, "billing setup: ${result.responseCode} ready=${client.isReady}")
        if (result.responseCode == BillingResponseCode.OK && client.isReady) return
        throw StoreDown(unavailable = result.responseCode == BillingResponseCode.BILLING_UNAVAILABLE)
    }

    private fun downFor(code: Int): StoreDown {
        Log.i(TAG, "billing call answered $code")
        return StoreDown(unavailable = code == BillingResponseCode.BILLING_UNAVAILABLE)
    }

    // ---------- entitlement ----------

    /* Plus = an active subscription to either product. Play's purchases query returns active
       subscriptions only (grace period included, expired, on hold and paused left out). */
    private suspend fun ownedPurchases(): List<Purchase> {
        ready()
        val r = client.queryPurchasesAsync(
            QueryPurchasesParams.newBuilder().setProductType(BillingClient.ProductType.SUBS).build()
        )
        if (r.billingResult.responseCode != BillingResponseCode.OK) throw downFor(r.billingResult.responseCode)
        return r.purchasesList.filter { p -> p.products.any { it in PRODUCT_IDS } }
    }

    private suspend fun isPro(): Boolean {
        val owned = ownedPurchases()
        // A purchase that finished while the app was closed (a pending one, a renewal on hold that cleared).
        owned.forEach { acknowledge(it) }
        return owned.any { it.purchaseState == Purchase.PurchaseState.PURCHASED }
    }

    private suspend fun acknowledge(p: Purchase) {
        if (p.purchaseState != Purchase.PurchaseState.PURCHASED || p.isAcknowledged) return
        val r = client.acknowledgePurchase(AcknowledgePurchaseParams.newBuilder().setPurchaseToken(p.purchaseToken).build())
        if (r.responseCode != BillingResponseCode.OK) {
            Log.w(TAG, "acknowledge failed: ${r.responseCode} ${r.debugMessage}")
        }
    }

    // ---------- products ----------

    private suspend fun loadDetails(): Map<String, ProductDetails> {
        if (details.size == PRODUCT_IDS.size) return details
        ready()
        val params = QueryProductDetailsParams.newBuilder().setProductList(
            PRODUCT_IDS.map {
                QueryProductDetailsParams.Product.newBuilder().setProductId(it).setProductType(BillingClient.ProductType.SUBS).build()
            }
        ).build()
        val r = client.queryProductDetails(params)
        if (r.billingResult.responseCode != BillingResponseCode.OK) throw downFor(r.billingResult.responseCode)
        val found = (r.productDetailsList ?: emptyList()).associateBy { it.productId }
        if (found.isNotEmpty()) details = found
        return found
    }

    /* The base plan (no offer id) that renews, and a free-trial offer if Play returned one for this user. */
    private fun basePlan(pd: ProductDetails): ProductDetails.SubscriptionOfferDetails? =
        pd.subscriptionOfferDetails?.firstOrNull { it.offerId == null } ?: pd.subscriptionOfferDetails?.firstOrNull()

    private fun trialOffer(pd: ProductDetails): ProductDetails.SubscriptionOfferDetails? =
        pd.subscriptionOfferDetails?.firstOrNull { o ->
            o.offerId != null && o.pricingPhases.pricingPhaseList.firstOrNull()?.priceAmountMicros == 0L
        }

    private suspend fun products(): JSONArray {
        val out = JSONArray()
        loadDetails().values.mapNotNull { pd ->
            val plan = basePlan(pd) ?: return@mapNotNull null
            val phase = plan.pricingPhases.pricingPhaseList.lastOrNull() ?: return@mapNotNull null
            val row = JSONObject()
                .put("id", pd.productId)
                .put("name", pd.name)
                .put("price", phase.formattedPrice)
                .put("amount", phase.priceAmountMicros / 1_000_000.0)
                .put("period", Period.parse(phase.billingPeriod)?.name ?: "")
            trialOffer(pd)?.pricingPhases?.pricingPhaseList?.firstOrNull()?.let { t ->
                Period.parse(t.billingPeriod)?.let { p ->
                    row.put("trial", p.name + " free").put("trialValue", p.value).put("trialUnit", p.unit)
                }
            }
            Pair(phase.priceAmountMicros, row)
        }.sortedBy { it.first }.forEach { out.put(it.second) }
        return out
    }

    /* ISO 8601 billing period (P1M, P1Y, P3D, P1W) in the words StoreKitHandler sends: unit
       day/week/month/year, name "month" for one, "3 days" for more. */
    private data class Period(val value: Int, val unit: String) {
        val name: String get() = if (value == 1) unit else "$value ${unit}s"
        companion object {
            fun parse(iso: String?): Period? {
                val m = Regex("""^P(\d+)([DWMY])$""").find(iso ?: return null) ?: return null
                val n = m.groupValues[1].toIntOrNull() ?: return null
                val unit = when (m.groupValues[2]) { "D" -> "day"; "W" -> "week"; "M" -> "month"; else -> "year" }
                return Period(n, unit)
            }
        }
    }

    // ---------- buying ----------

    private suspend fun buy(id: String): Pair<Boolean, String> {
        purchasing?.let { return Pair(runCatching { isPro() }.getOrDefault(false), "busy") }
        val pd = loadDetails()[id] ?: return Pair(isPro(), "not available")
        val offer = trialOffer(pd) ?: basePlan(pd) ?: return Pair(isPro(), "not available")
        val act = activity() ?: return Pair(isPro(), "failed")
        val wait = CompletableDeferred<Pair<Boolean, String>>()
        purchasing = wait
        try {
            val params = BillingFlowParams.newBuilder().setProductDetailsParamsList(
                listOf(
                    BillingFlowParams.ProductDetailsParams.newBuilder()
                        .setProductDetails(pd)
                        .setOfferToken(offer.offerToken)
                        .build()
                )
            ).build()
            val launched = client.launchBillingFlow(act, params)
            when (launched.responseCode) {
                BillingResponseCode.OK -> {}
                BillingResponseCode.USER_CANCELED -> return Pair(isPro(), "cancelled")
                BillingResponseCode.ITEM_ALREADY_OWNED -> return Pair(isPro(), "")
                else -> return Pair(runCatching { isPro() }.getOrDefault(false), "failed")
            }
            return wait.await()
        } finally {
            purchasing = null
        }
    }

    /* Play's answer to a purchase: the one buy() waits for, or one that arrives on its own (a pending
       purchase completing, a purchase started from the Play Store). Runs on the main thread. */
    override fun onPurchasesUpdated(result: BillingResult, purchases: MutableList<Purchase>?) {
        val ours = purchases.orEmpty().filter { p -> p.products.any { it in PRODUCT_IDS } }
        scope.launch {
            val answer: Pair<Boolean, String> = when (result.responseCode) {
                BillingResponseCode.OK -> {
                    ours.forEach { acknowledge(it) }
                    when {
                        ours.any { it.purchaseState == Purchase.PurchaseState.PURCHASED } -> Pair(true, "")
                        ours.any { it.purchaseState == Purchase.PurchaseState.PENDING } -> Pair(false, "pending")
                        else -> Pair(runCatching { isPro() }.getOrDefault(false), "failed")
                    }
                }
                BillingResponseCode.USER_CANCELED -> Pair(runCatching { isPro() }.getOrDefault(false), "cancelled")
                BillingResponseCode.ITEM_ALREADY_OWNED -> Pair(runCatching { isPro() }.getOrDefault(false), "")
                else -> Pair(runCatching { isPro() }.getOrDefault(false), "failed")
            }
            val waiting = purchasing
            if (waiting != null && !waiting.isCompleted) {
                waiting.complete(answer)
            } else if (result.responseCode == BillingResponseCode.OK && ours.isNotEmpty()) {
                // Nobody asked: tell the page so it reads its entitlement again now (iOS transactionArrived).
                onEntitlementsChanged()
            }
        }
    }

    /* Play has no separate restore: its purchases query is the account's own list, read fresh. */
    private suspend fun restore(): Pair<Boolean, String> {
        val pro = isPro()
        return Pair(pro, "")
    }

    fun end() {
        try { client.endConnection() } catch (_: Exception) {}
    }
}
