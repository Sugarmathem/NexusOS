'use client';

import { useEffect, useRef, useState } from 'react';
import { Search, X } from 'lucide-react';

interface SearchBarProps {
  placeholder: string;
  onSearch: (query: string) => void;
}

export default function SearchBar({ placeholder, onSearch }: SearchBarProps) {
  const [query, setQuery] = useState('');
  const debounceRef = useRef<number | null>(null);
  const onSearchRef = useRef(onSearch);

  // Keep a live ref so the debounced callback always calls the latest handler.
  useEffect(() => {
    onSearchRef.current = onSearch;
  }, [onSearch]);

  // Cleanup the pending debounce on unmount.
  useEffect(() => () => {
    if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);
  }, []);

  const handleChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const value = event.target.value;
    setQuery(value);

    if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);
    debounceRef.current = window.setTimeout(() => {
      onSearchRef.current(value);
    }, 300);
  };

  const handleClear = () => {
    setQuery('');
    if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);
    onSearchRef.current('');
  };

  return (
    <div className="relative w-full max-w-md">
      <Search
        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-emerald-700"
        aria-hidden="true"
      />
      <input
        type="text"
        value={query}
        onChange={handleChange}
        placeholder={placeholder}
        aria-label={placeholder}
        className="w-full min-h-10 rounded-lg border border-emerald-950/10 bg-white/50 py-2 pl-9 pr-9 text-sm text-emerald-950 shadow-[inset_0_2px_6px_rgba(18,15,36,0.08)] outline-none backdrop-blur-md placeholder:text-slate-500 focus-visible:ring-2 focus-visible:ring-emerald-700"
      />
      {query && (
        <button
          type="button"
          onClick={handleClear}
          aria-label="Clear search"
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-500 transition-colors hover:bg-black/5 hover:text-emerald-950"
        >
          <X size={16} />
        </button>
      )}
    </div>
  );
}