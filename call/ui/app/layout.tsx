import localFont from 'next/font/local';
import { CallChrome } from '@/components/app/call-chrome';
import { ThemeProvider } from '@/components/app/theme-provider';
import { LETTERS } from '@/lib/letters';
import { cn } from '@/lib/shadcn/utils';
import '@/styles/globals.css';
import '@/styles/shell.css';

// Inter Tight, self-hosted under the SIL OFL in fonts/InterTight-OFL.txt.
const tight = localFont({
  display: 'swap',
  variable: '--font-ui',
  src: '../fonts/InterTight-Variable.woff2',
  weight: '100 900',
});

const commitMono = localFont({
  display: 'swap',
  variable: '--font-commit-mono',
  src: [
    {
      path: '../fonts/CommitMono-400-Regular.otf',
      weight: '400',
      style: 'normal',
    },
    {
      path: '../fonts/CommitMono-700-Regular.otf',
      weight: '700',
      style: 'normal',
    },
    {
      path: '../fonts/CommitMono-400-Italic.otf',
      weight: '400',
      style: 'italic',
    },
    {
      path: '../fonts/CommitMono-700-Italic.otf',
      weight: '700',
      style: 'italic',
    },
  ],
});

interface RootLayoutProps {
  children: React.ReactNode;
}

export default function RootLayout({ children }: RootLayoutProps) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={cn(tight.variable, commitMono.variable, 'font-sans antialiased')}
    >
      <head>
        <title>Viventium AI</title>
        <meta name="description" content="Viventium AI by xPerfect.ai: your own AI, on your Mac" />
        <script dangerouslySetInnerHTML={{ __html: LETTERS }} />
      </head>
      <body className="overflow-x-hidden">
        <ThemeProvider
          attribute="class"
          defaultTheme="system"
          enableSystem
          disableTransitionOnChange
        >
          <CallChrome
            agentName={process.env.AGENT_NAME}
            tokenServerId={process.env.LIVEKIT_TOKEN_SERVER_ID}
          >
            {children}
          </CallChrome>
        </ThemeProvider>
      </body>
    </html>
  );
}
