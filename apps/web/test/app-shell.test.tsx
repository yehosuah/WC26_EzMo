import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppShell } from "@/components/app-shell";

let currentPathname = "/matches";

vi.mock("next/navigation", () => ({
  usePathname: () => currentPathname
}));

beforeEach(() => {
  currentPathname = "/matches";
});

describe("AppShell", () => {
  it("renders the platform navigation and marks the active route", () => {
    render(
      <AppShell>
        <main>Content</main>
      </AppShell>
    );

    expect(screen.getByText("WC26")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Matches" })).toHaveAttribute("href", "/matches");
    expect(screen.getByRole("link", { name: "Teams" })).toHaveAttribute("href", "/teams");
    expect(screen.getByRole("link", { name: "Tournaments" })).toHaveAttribute("href", "/tournaments");
    expect(screen.getByRole("link", { name: "Players" })).toHaveAttribute("href", "/players");
    expect(screen.getByRole("link", { name: "Model" })).toHaveAttribute("href", "/model");
    expect(screen.getByRole("link", { name: "Jobs" })).toHaveAttribute("href", "/jobs");
    expect(screen.getByRole("link", { name: "Data Health" })).toHaveAttribute("href", "/data-health");
    expect(screen.getByRole("link", { name: "Matches" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("WC26 only")).toBeInTheDocument();
  });
});
