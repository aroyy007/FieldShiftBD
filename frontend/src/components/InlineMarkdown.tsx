import React from 'react';
import { Text, TextProps } from 'react-native';

/** Renders `**bold**` as bold and turns a leading `* ` into a bullet; other text is shown as-is. */
export function InlineMarkdown({ text, ...props }: { text: string } & TextProps) {
  const lines = text.split('\n').map(line => line.replace(/^\s*[*-]\s+/, '• '));
  return (
    <Text {...props}>
      {lines.map((line, lineIndex) => (
        <Text key={lineIndex}>
          {line.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <Text key={i} style={{ fontWeight: '700' }}>{part}</Text> : part.replace(/\*/g, '')))}
          {lineIndex < lines.length - 1 ? '\n' : ''}
        </Text>
      ))}
    </Text>
  );
}
