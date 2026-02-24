#!/usr/bin/env python3
"""
Lead Machine - CLI Interface

Find every business in any category, anywhere in America.
Extract owner names, emails, and phone numbers automatically.

Usage:
    # Find all title companies in Ohio
    python cli.py --category "title company" --states OH

    # Find all title companies in Ohio AND Texas
    python cli.py --category "title company" --states OH TX

    # Find all title companies nationwide (ZIP code grid)
    python cli.py --category "title company" --nationwide --zip-file us_zipcodes.csv

    # Specific cities only
    python cli.py --category "title company" --locations "Columbus OH" "Cleveland OH" "Cincinnati OH"

    # Skip expensive steps
    python cli.py --category "title company" --states OH --skip-ai --skip-api

    # Enrich existing list
    python cli.py --enrich-only --input output/title_company_OH_ALL.json

    # Just Google Maps discovery
    python cli.py --category "title company" --states OH --maps-only
"""
import argparse
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from pipeline import Pipeline


def main():
    parser = argparse.ArgumentParser(
        description="Lead Machine - Find every business, get every owner's contact info.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python cli.py --category "title company" --states OH
  python cli.py --category "plumber" --states CA TX FL
  python cli.py --category "dentist" --locations "Miami FL" "Orlando FL"
  python cli.py --category "title company" --nationwide --zip-file us_zipcodes.csv
  python cli.py --enrich-only --input output/previous_results.json
        """,
    )

    # What to find
    parser.add_argument("--category", "-c", type=str, default="title company",
                        help="Business category to search (default: 'title company')")

    # Where to search
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--states", "-s", nargs="+", type=str,
                       help="State abbreviations (e.g., OH TX FL)")
    where.add_argument("--locations", "-l", nargs="+", type=str,
                       help="Specific locations (e.g., 'Columbus OH' 'Miami FL')")
    where.add_argument("--nationwide", action="store_true",
                       help="Search entire USA")

    # ZIP code grid for nationwide
    parser.add_argument("--zip-file", type=str,
                        help="CSV file with US ZIP codes (for nationwide geo-grid)")

    # Pipeline control
    parser.add_argument("--maps-only", action="store_true",
                        help="Only run Google Maps discovery")
    parser.add_argument("--search-only", action="store_true",
                        help="Only run search engine discovery")
    parser.add_argument("--enrich-only", action="store_true",
                        help="Only run enrichment on existing data")
    parser.add_argument("--input", "-i", type=str,
                        help="Input file for enrich-only mode (JSON or CSV)")

    # Skip steps
    parser.add_argument("--skip-maps", action="store_true", help="Skip Google Maps")
    parser.add_argument("--skip-search", action="store_true", help="Skip search engines")
    parser.add_argument("--skip-crawl", action="store_true", help="Skip website crawling")
    parser.add_argument("--skip-ai", action="store_true", help="Skip AI extraction")
    parser.add_argument("--skip-bbb", action="store_true", help="Skip BBB enrichment")
    parser.add_argument("--skip-api", action="store_true", help="Skip API enrichment")

    # AI provider
    parser.add_argument("--ai-provider", type=str, default="gemini",
                        choices=["gemini", "firecrawl"],
                        help="AI extraction provider (default: gemini)")

    args = parser.parse_args()

    # Validate
    if not args.states and not args.locations and not args.nationwide and not args.enrich_only:
        parser.error("Specify --states, --locations, --nationwide, or --enrich-only")

    if args.nationwide and not args.zip_file:
        print("  WARNING: Nationwide without --zip-file will use city-by-city approach (~70% coverage)")
        print("  For 100% coverage, provide a ZIP code CSV with --zip-file")
        print()

    # Build pipeline
    pipe = Pipeline(
        category=args.category,
        states=args.states or [],
        locations=args.locations or [],
        zip_file=args.zip_file,
        skip_maps=args.skip_maps or args.search_only or args.enrich_only,
        skip_search=args.skip_search or args.maps_only or args.enrich_only,
        skip_crawl=args.skip_crawl or args.maps_only or args.search_only,
        skip_ai=args.skip_ai or args.maps_only or args.search_only,
        skip_bbb=args.skip_bbb or args.maps_only or args.search_only,
        skip_api=args.skip_api or args.maps_only or args.search_only,
        ai_provider=args.ai_provider,
    )

    # Enrich-only mode
    if args.enrich_only:
        if not args.input:
            parser.error("--enrich-only requires --input file")
        pipe.load_existing(args.input)
        pipe.crawl()
        pipe.extract()
        pipe.enrich()
        pipe.score()
        pipe.export()
        return

    # Nationwide mode
    if args.nationwide:
        from config.settings import US_STATES
        pipe.states = list(US_STATES.keys())

    # Run
    pipe.run()


if __name__ == "__main__":
    main()
