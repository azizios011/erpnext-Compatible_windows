import { mountVueIsland } from "@framework/ui/island";

import Page from "./convention_collective_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
