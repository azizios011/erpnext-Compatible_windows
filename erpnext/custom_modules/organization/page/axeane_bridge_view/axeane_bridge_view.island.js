import { mountVueIsland } from "@framework/ui/island";

import Page from "./axeane_bridge_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
