package app.grabbox

import androidx.compose.ui.test.assertExists
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import org.junit.Rule
import org.junit.Test

class MainActivitySmokeTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<MainActivity>()

    @Test
    fun mainTabsRenderAfterLaunch() {
        composeRule.onNodeWithText("Grab").assertExists()
        composeRule.onNodeWithText("Browse").assertExists()
    }
}
