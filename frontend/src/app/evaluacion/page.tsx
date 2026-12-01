import type { Metadata } from "next";
import { EvalDashboard } from "@/components/EvalDashboard";

export const metadata: Metadata = {
  title: "Evaluación · Normativa Pyme",
  description: "Ablation de técnicas RAG: cuánto aporta cada una en calidad, latencia y costo.",
};

export default function EvaluacionPage() {
  return <EvalDashboard />;
}
