import { createFileRoute } from "@tanstack/react-router";
import OverviewPage from "@/overview/OverviewPage";

export const Route = createFileRoute("/_authed/")({
  head: () => ({
    meta: [
      { title: "Your followers | RealCount" },
      { name: "description", content: "Your X followers, scored for likely bot behaviour by activity and network ties." },
    ],
  }),
  component: OverviewPage,
});