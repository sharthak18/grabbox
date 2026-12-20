package app.grabbox.service

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build

/**
 * The network rules: "Wi-Fi only", and whether metered connections are
 * allowed.
 *
 * The engine does not know about Android. It asks a policy - a callable
 * that answers "may I use the network right now?" - before it starts a
 * segment and before it retries one. When the answer is no, the
 * transfer *waits* rather than failing, so the download resumes by
 * itself when the phone is back on Wi-Fi.
 *
 * That distinction matters. A download that fails when the user walks
 * out of Wi-Fi range is broken; one that pauses and picks up later is
 * what a download manager is for.
 */
object NetworkPolicy {

    /** The rules, as the UI stores them. */
    data class Rules(
        /** Only download while on an unmetered network. */
        val wifiOnly: Boolean = false,
        /** Allow downloads on a metered (mobile data) connection. */
        val allowMetered: Boolean = true,
    )

    /** The rules currently in force. */
    @Volatile
    var rules: Rules = Rules()
        private set

    /** Update the rules. */
    fun update(newRules: Rules) {
        rules = newRules
    }

    /**
     * True when the network may be used right now.
     *
     * With no rules at all the answer is yes - a download should not
     * refuse to start because nobody filled in the settings.
     */
    fun allowed(context: Context): Boolean = allowedWith(context, rules)

    /**
     * True when the network may be used under these rules.
     *
     * A job's own rules are combined with the global ones: the strictest
     * applies, because "this job is Wi-Fi only" and "no metered
     * networks" both mean the same thing to the user.
     */
    fun allowedWith(context: Context, rules: Rules): Boolean {
        if (!rules.wifiOnly && rules.allowMetered) return true
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE)
            as? ConnectivityManager ?: return true
        val network = manager.activeNetwork ?: return !rules.wifiOnly
        val capabilities = manager.getNetworkCapabilities(network) ?: return true

        val connected = capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
        if (!connected) return false

        val unmetered = capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
        if (rules.wifiOnly && !unmetered) return false
        if (!rules.allowMetered && !unmetered) return false
        return true
    }

    /** A plain-English reason the network is not allowed. */
    fun blockedReason(context: Context): String? {
        if (allowed(context)) return null
        val current = rules
        return when {
            current.wifiOnly -> "Waiting for Wi-Fi"
            !current.allowMetered -> "Waiting for an unmetered connection"
            else -> "No network connection"
        }
    }

    /** True when the device is on a metered connection right now. */
    fun isMetered(context: Context): Boolean {
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE)
            as? ConnectivityManager ?: return false
        val network = manager.activeNetwork ?: return false
        val capabilities = manager.getNetworkCapabilities(network) ?: return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            return !capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
        }
        return false
    }
}
