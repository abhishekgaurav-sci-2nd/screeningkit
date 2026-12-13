import type { Metadata } from "next";
import { SavePdfPageButton } from "@/components/PrintKit";
import { Logo } from "@/components/ui";

export const metadata: Metadata = { title: "Privacy notice · Candidate screening" };

/**
 * The privacy notice a candidate can open from the welcome page. This is a DRAFT written from what the application does, with the company's
 * own details left as visible placeholders. Legal owns the final wording. When the company has its own notice, set PRIVACY_NOTICE_URL on the
 * backend and the welcome page links there instead of to this page.
 */
const SECTIONS: { title: string; body: React.ReactNode }[] = [
  {
    title: "Who is responsible",
    body: <p>ScreenKit runs this screening. For questions about your data, or to ask for access to it or for it to be deleted, write to
      screening@example.com.</p>,
  },
  {
    title: "What is collected during the screening",
    body: (
      <ul className="list-disc space-y-1 pl-5">
        <li>Your name, email address and contact number, as your recruiter entered them, and your resume if one was attached.</li>
        <li>Your answers: what you type, and what you say (a written transcript and an audio recording of each spoken answer).</li>
        <li>A video recording of your camera, with sound, for the length of the screening.</li>
        <li>Signals during the test: leaving the window, pasting, typing patterns, whether your face is in view and where you look, and
          whether a phone, book or second screen appears on camera. Face and object detection run in your browser.</li>
        <li>The result of the setup check: whether your camera, microphone and lighting worked.</li>
        <li>Your code and the results of running it against the tests.</li>
        <li>That you agreed to the screening, which text you agreed to, and when.</li>
      </ul>
    ),
  },
  {
    title: "Optional checks",
    body: <p>Some screenings also check that the person on camera is the same person throughout. It is switched on
      only for some screenings. When it is on, you are asked to agree and to take a photo of your face at the setup check, and the screening
      cannot start without it. The photo you give is kept only in the server&apos;s memory during your screening, never saved to disk, and
      only a score is kept. You can remove your photo during setup and take it again.</p>,
  },
  {
    title: "Why, and who decides",
    body: <p>The recordings and answers are used to assess your skills for the role. The questions are asked by an AI interviewer, and AI
      helps to rate your answers against a marking guide. <strong>A person always reviews every concern and makes the decision.</strong>{" "}
      Nothing here decides about you automatically.</p>,
  },
  {
    title: "Who can see it",
    body: <p>Recruiters, reviewers and administrators at ScreenKit who handle this role. They sign in to see it.</p>,
  },
  {
    title: "Who else handles it for us",
    body: <p>Cloud services that store recordings, read questions aloud, rate answers with AI and send email. They process your data on
      our behalf. Your recordings, answers and records are stored in Mumbai, India. The text of your answers is also sent to an AI service to be rated, and
      that service processes it in the Asia Pacific region. Your code runs in a sandbox on our own servers.</p>,
  },
  {
    title: "How long it is kept",
    body: <p>Recordings are kept for 60 days, and the rest of your record, including your agreement, for 365 days, then
      deleted. You can ask for earlier deletion at any time.</p>,
  },
  {
    title: "Your choices",
    body: <p>You can ask to see, correct or delete your data, and you can decline the optional checks. If you decline the camera, speak to
      your recruiter first about an alternative. Contact screening@example.com.</p>,
  },
];

export default function PrivacyNotice() {
  return (
    <main className="min-h-screen bg-ink-50 px-4 py-10">
      <div className="mx-auto max-w-3xl space-y-6">
        <Logo />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-3xl font-extrabold text-ink-900">Privacy notice</h1>
          <SavePdfPageButton name="Privacy-notice" />
        </div>
        <p className="text-ink-600">How your information is used when you take a technical screening.</p>
        {SECTIONS.map((s) => (
          <section key={s.title} className="card space-y-2 p-6">
            <h2 className="text-lg font-bold text-ink-900">{s.title}</h2>
            <div className="text-sm leading-relaxed text-ink-700">{s.body}</div>
          </section>
        ))}
        <p className="pb-6 text-xs text-ink-400 print:hidden">You can close this page and go back to your screening.</p>
      </div>
    </main>
  );
}
