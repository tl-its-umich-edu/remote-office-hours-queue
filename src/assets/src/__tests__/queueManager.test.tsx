import * as React from "react";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { HelmetProvider } from "react-helmet-async";
import { QueueManagerPage } from "../components/queueManager";
import type { QueueHost, User } from "../models";
import { useQueueWebSocket } from "../services/sockets";

jest.mock("react-router-dom", () => {
  // React Router needs TextEncoder, which Jest's jsdom does not provide.
  const { TextEncoder } = jest.requireActual("node:util");
  globalThis.TextEncoder ??= TextEncoder;
  return jest.requireActual("react-router-dom");
});
jest.mock("../services/sockets", () => ({
  useQueueWebSocket: jest.fn(),
  useUserWebSocket: jest.fn(),
}));

const host: User = { id: 1, username: "host", first_name: "Test", last_name: "Host" };

function renderQueue(description: string) {
  const queue: QueueHost = {
    id: 1,
    name: "Test office hours",
    status: "open",
    created_at: "2026-11-01T12:00:00Z",
    description,
    hosts: [host],
    allowed_backends: ["inperson"],
    inperson_location: "",
    my_meeting: null,
    line_length: 0,
    current_announcement: [],
    meeting_set: [],
  };
  jest.mocked(useQueueWebSocket).mockImplementation((_id, onUpdate) => {
    React.useEffect(() => {
      onUpdate(queue);
    }, []);
    return undefined;
  });

  render(
    <HelmetProvider>
      <MemoryRouter initialEntries={["/manage/1"]}>
        <Routes>
          <Route path="/manage/:queue_id" element={
            <QueueManagerPage
              user={host}
              backends={[]}
              defaultBackend="inperson"
              loginUrl="/login"
              otpRequestBuffer={0}
            />
          } />
        </Routes>
      </MemoryRouter>
    </HelmetProvider>,
  );

  return screen.getByRole("heading", { name: "Manage: Test office hours" });
}

it("shows the existing queue description below the manager heading as plain text", () => {
  const description = "Bring your <notes> and questions.";
  const heading = renderQueue(`  ${description}  `);
  const paragraph = screen.getByText(description);
  expect(heading.nextElementSibling).toBe(paragraph);
  expect(paragraph.textContent).toBe(description);
  expect(paragraph.tagName).toBe("P");
});

it.each(["", " \t\n "])("adds no description paragraph for %j", (description) => {
  const heading = renderQueue(description);
  const visitorLink = screen.getByRole("link", { name: "View as visitor" });
  expect(heading.nextElementSibling?.contains(visitorLink)).toBe(true);
});
