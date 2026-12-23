import { mountVueIsland } from "@framework/ui/island";

import Page from "./etat_de_resultat.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
