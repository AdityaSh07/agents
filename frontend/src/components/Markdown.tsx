import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Replies from the assistant. Links and images are left out, because the text comes from an LLM. */
export function Markdown({ children }: { children: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={["img"]}
        components={{ a: ({ children }) => <>{children}</> }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
