import { Link } from "react-router";

import { useAuth } from "../auth";
import { Logo, PageHead } from "../components/ui";

/** Keep this true: update it when the app stores more or uses another outside service. */
export function AboutPage() {
  const { user } = useAuth();
  return (
    <div className="page-body page-narrow about">
      {!user && <Logo />}
      <PageHead title="About this demo">{!user && <Link to="/login">Back to log in</Link>}</PageHead>
      <p>
        PolicyPilot is a demo project. It shows how an AI assistant could answer policy questions and fill in leave
        and expense requests. It is not a business, and nothing in it is real.
      </p>

      <section>
        <h2>Not a real company</h2>
        <ul>
          <li>
            Acme Tech, its handbook and the demo people are made up. Any likeness to a real company or person is a
            coincidence.
          </li>
          <li>
            This project does not imitate or speak for anyone. It has no connection to any real company, including
            ones with a similar name.
          </li>
          <li>Nothing is sold here. You will never be asked for money or card details.</li>
        </ul>
      </section>

      <section>
        <h2>Nothing here counts</h2>
        <ul>
          <li>An approved request is only an example. Nobody gets real leave or real money.</li>
          <li>The assistant is AI and can be wrong. Don't use its answers as HR, legal or financial advice.</li>
        </ul>
      </section>

      <section>
        <h2>Before you type anything</h2>
        <ul>
          <li>
            Just testing? Use a demo account, so you don't have to enter any details. Visitors share these accounts, so
            others can see your chats there.
          </li>
          <li>
            If you sign up, your chats are your own, but other visitors can still see your name, requests and receipts.
            Anyone can log in as the demo manager or HR.
          </li>
          <li>Sign up with a made-up name and address, such as asha@demo, and a password you use nowhere else.</li>
          <li>Don't enter real personal, health, work or payment details, and don't attach real receipts.</li>
        </ul>
      </section>

      <section>
        <h2>Where it goes</h2>
        <ul>
          <li>
            Your messages and photos go to outside AI services, NVIDIA or Groq, to work out a reply. Handbook searches
            go to Pinecone. LangSmith may keep a copy of all this, to help find mistakes.
          </li>
          <li>
            The demo never emails you. It may email the project owner about requests, sent with Resend. Those emails can
            include your name and what you typed.
          </li>
          <li>The rest is kept in the demo's database.</li>
          <li>The only cookie keeps you logged in. There are no ads and no visitor tracking.</li>
          <li>The services named here belong to their owners, who have no part in this project.</li>
        </ul>
      </section>
    </div>
  );
}
